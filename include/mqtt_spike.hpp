#pragma once

#include "ca_cert.hpp"
#include "config.hpp"
#include "command_event.hpp"
#include "dispatch.hpp"
#include "message_assembly.hpp"
#include "network.hpp"
#include "tls_time.hpp"
#include "udp_sender.hpp"

#include <lwip/apps/mqtt.h>
#include <lwip/apps/mqtt_priv.h>
#include <lwip/apps/sntp.h>
#include <lwip/altcp_tls.h>
#include <mbedtls/ssl.h>
#include <malloc.h>

namespace mqtt_spike {

inline mqtt_client_t* client = nullptr;
inline altcp_tls_config* tls_config = nullptr;
inline bool pending = false;
inline bool subscribed = false;
inline bool subscription_pending = false;
inline bool clock_running = false;
inline bool clock_reported = false;
inline absolute_time_t retry_at = nil_time;
inline absolute_time_t deadline = nil_time;
inline absolute_time_t status_at = nil_time;
inline absolute_time_t clock_deadline = nil_time;
inline mqtt_connect_client_info_t connection_info = {};
inline message_assembly::Buffer incoming;

inline void event_result(void*, err_t result) {
    app_log::write<app_log::Level::info>("event=EVENT_PUBLISH_ACK code=%d\n", result);
}

inline void publish_event(const command::ParsedCommand& parsed, const char* status, const char* code) {
    char payload[640] = {};
    const int length = command_event::encode(parsed, config::gateway_id, status, code, payload, sizeof(payload));
    if (length < 0) {
        app_log::write<app_log::Level::error>("event=EVENT_NOT_PUBLISHED reason=UNRECOVERABLE_FIELDS\n");
        return;
    }
    char topic[128] = {};
    const int topic_length = std::snprintf(topic, sizeof(topic), "ddcp/v1/gateways/%s/events", config::gateway_id);
    if (topic_length <= 0 || static_cast<std::size_t>(topic_length) >= sizeof(topic)) return;
    const err_t result = mqtt_publish(client, topic, payload, length, 1, 0, event_result, nullptr);
    app_log::write<app_log::Level::info>("event=EVENT_PUBLISH command_id=%s code=%d\n", parsed.command_id, result);
}

inline void incoming_publish(void*, const char* topic, u32_t total) {
    incoming.reset();
    char expected_topic[128] = {};
    const int length = std::snprintf(expected_topic, sizeof(expected_topic),
                                    "ddcp/v1/gateways/%s/commands", config::gateway_id);
    if (length <= 0 || static_cast<std::size_t>(length) >= sizeof(expected_topic) ||
        topic == nullptr || std::strcmp(topic, expected_topic) != 0) return;
    if (!incoming.begin(total)) {
        app_log::write<app_log::Level::error>("event=COMMAND_REJECTED reason=%s total=%lu\n",
            total > command::max_message_bytes ? "COMMAND_OVERSIZE" : "INVALID_PAYLOAD",
            static_cast<unsigned long>(total));
    }
}

inline void incoming_data(void*, const u8_t* data, u16_t length, u8_t flags) {
    if (!incoming.active) return;
    const auto assembled = incoming.append(data, length, (flags & MQTT_DATA_FLAG_LAST) != 0);
    if (assembled == message_assembly::Result::pending) return;
    if (assembled == message_assembly::Result::rejected) {
        app_log::write<app_log::Level::error>("event=COMMAND_REJECTED reason=INVALID_PAYLOAD\n");
        return;
    }
    command::ParsedCommand parsed;
    const auto result = command::parse(incoming.data, incoming.used, parsed);
    if (result != command::ParseResult::ok) {
        app_log::write<app_log::Level::error>("event=COMMAND_REJECTED reason=%s\n",
                                             dispatch::rejected_for(result).result_code);
        publish_event(parsed, "REJECTED", dispatch::rejected_for(result).result_code);
        return;
    }
    app_log::write<app_log::Level::info>("event=COMMAND_RECEIVED command_id=%s\n", parsed.command_id);
    const validation::Allowlist allowlist{{{config::target_id, config::target_mac}}, 1};
    const auto decision = validation::decide(parsed, config::gateway_id, allowlist);
    std::uint8_t packet[wol::packet_size] = {};
    const auto event = dispatch::handle(decision, packet);
    if (decision.code != validation::DecisionCode::ok) {
        app_log::write<app_log::Level::info>("event=COMMAND_REJECTED command_id=%s reason=%s\n",
                                             parsed.command_id, event.result_code);
        publish_event(parsed, "REJECTED", event.result_code);
        return;
    }
    app_log::write<app_log::Level::info>("event=COMMAND_DISPATCHED command_id=%s bytes=%zu\n",
                                         parsed.command_id, sizeof(packet));
    const err_t sent = udp_sender::send(packet);
    const auto sent_event = dispatch::send_result(sent == ERR_OK);
    app_log::write<app_log::Level::info>("event=%s command_id=%s code=%d\n", sent_event.status,
                                         parsed.command_id, sent);
    publish_event(parsed, sent_event.status, sent_event.result_code);
}

inline void tls_debug(void*, int level, const char*, int line, const char* message) {
    if (level <= 2)
        app_log::write<app_log::Level::debug>("event=TLS_TRACE level=%d line=%d message=%s", level, line,
                                              message);
}

inline void memory_report() {
    const auto memory = mallinfo();
    app_log::write<app_log::Level::info>("event=MEMORY heap_used=%d heap_free=%d\n", memory.uordblks,
                                         memory.fordblks);
}

inline void subscription_result(void*, err_t result) {
    subscription_pending = false;
    subscribed = result == ERR_OK;
    retry_at = make_timeout_time_ms(5000);
    app_log::write<app_log::Level::info>("event=MQTT_SUBACK code=%d\n", result);
}

inline void connection_result(mqtt_client_t* connected_client, void*, mqtt_connection_status_t status) {
    incoming.reset();
    pending = false;
    subscribed = false;
    subscription_pending = false;
    retry_at = make_timeout_time_ms(status == MQTT_CONNECT_ACCEPTED ? 5000 : 180000);
    if (status == MQTT_CONNECT_ACCEPTED) {
        app_log::write<app_log::Level::info>("event=MQTT_CONNECTION status=%d\n", static_cast<int>(status));
    } else {
        app_log::write<app_log::Level::error>("event=MQTT_CONNECTION status=%d\n", static_cast<int>(status));
    }
    if (status != MQTT_CONNECT_ACCEPTED) network::dns_state.resolved = false;
    if (status == MQTT_CONNECT_ACCEPTED) {
        auto* context = connected_client->conn != nullptr
            ? static_cast<mbedtls_ssl_context*>(altcp_tls_context(connected_client->conn)) : nullptr;
        const auto flags = context != nullptr ? mbedtls_ssl_get_verify_result(context) : 0xffffffffU;
        if (flags != 0) {
            app_log::write<app_log::Level::error>("event=TLS_VERIFY_FAILED flags=%lu\n",
                                                  static_cast<unsigned long>(flags));
            mqtt_disconnect(connected_client);
            network::dns_state.resolved = false;
            retry_at = make_timeout_time_ms(180000);
            return;
        }
        app_log::write<app_log::Level::info>("event=TLS_READY version=%s cipher=%s verify_flags=0\n",
                                             mbedtls_ssl_get_version(context),
                                             mbedtls_ssl_get_ciphersuite(context));
    }
    memory_report();
}

inline void disconnect() {
    incoming.reset();
    network::dns_state.resolved = false;
    if (client != nullptr) mqtt_disconnect(client);
    pending = false;
    subscribed = false;
    subscription_pending = false;
    retry_at = make_timeout_time_ms(5000);
    if (clock_running) sntp_stop();
    clock_running = false;
}

inline void tick() {
    if (!config::mqtt_enabled || config::mqtt_password[0] == '\0') {
        if (time_reached(status_at)) {
            app_log::write<app_log::Level::info>(
                "event=MQTT_BLOCKED reason=%s\n",
                !config::mqtt_enabled ? "NOT_ENABLED" : "CREDENTIALS_MISSING");
            status_at = make_timeout_time_ms(10000);
        }
        return;
    }
    if (!clock_running) {
        sntp_setoperatingmode(SNTP_OPMODE_POLL);
        sntp_setservername(0, config::ntp_server);
        sntp_init();
        clock_running = true;
        clock_deadline = make_timeout_time_ms(30000);
        app_log::write<app_log::Level::info>("event=TIME_SYNC_STARTED\n");
    }
    if (!tls_time::ready()) {
        if (time_reached(clock_deadline)) {
            app_log::write<app_log::Level::error>("event=TIME_SYNC_TIMEOUT\n");
            sntp_stop();
            clock_running = false;
            clock_deadline = make_timeout_time_ms(30000);
        }
        return;
    }
    if (!clock_reported) {
        app_log::write<app_log::Level::info>("event=TIME_READY utc=%lld\n",
                                             static_cast<long long>(tls_time::now(nullptr)));
        clock_reported = true;
    }
    if (!network::dns_state.resolved) return;
    if (client != nullptr && mqtt_client_is_connected(client)) {
        if (!subscribed && !subscription_pending && time_reached(retry_at)) {
            char topic[128] = {};
            const int length = std::snprintf(topic, sizeof(topic), "ddcp/v1/gateways/%s/commands", config::gateway_id);
            if (length <= 0 || static_cast<std::size_t>(length) >= sizeof(topic)) return;
            subscription_pending = true;
            const err_t result = mqtt_subscribe(client, topic, 1, subscription_result, nullptr);
            if (result != ERR_OK) {
                subscription_pending = false;
                retry_at = make_timeout_time_ms(5000);
                app_log::write<app_log::Level::error>("event=MQTT_SUBSCRIBE_FAILED code=%d\n", result);
            }
        }
        if (time_reached(status_at)) {
            app_log::write<app_log::Level::info>("event=MQTT_READY subscribed=%d\n", subscribed);
            memory_report();
            status_at = make_timeout_time_ms(10000);
        }
        return;
    }
    if (pending) {
        if (time_reached(deadline)) {
            app_log::write<app_log::Level::error>("event=MQTT_CONNECT_TIMEOUT\n");
            disconnect();
        }
        return;
    }
    if (!time_reached(retry_at)) return;
    retry_at = make_timeout_time_ms(5000);
    if (tls_config == nullptr) {
        tls_config = altcp_tls_create_config_client(tls::ca_pem, sizeof(tls::ca_pem));
        if (tls_config == nullptr) {
            app_log::write<app_log::Level::error>("event=TLS_CONFIG_FAILED\n");
            return;
        }
    }
    if (client == nullptr) {
        client = mqtt_client_new();
        if (client != nullptr) mqtt_set_inpub_callback(client, incoming_publish, incoming_data, nullptr);
    }
    if (client == nullptr) {
        app_log::write<app_log::Level::error>("event=MQTT_ALLOC_FAILED\n");
        return;
    }
    connection_info.client_id = config::gateway_id;
    connection_info.client_user = config::mqtt_username;
    connection_info.client_pass = config::mqtt_password;
    connection_info.keep_alive = 30;
    connection_info.tls_config = tls_config;
    pending = true;
    deadline = make_timeout_time_ms(30000);
    memory_report();
    const err_t result = mqtt_client_connect(client, &network::dns_state.address,
                                             config::broker_port, connection_result, nullptr, &connection_info);
    if (result != ERR_OK) {
        pending = false;
        network::dns_state.resolved = false;
        app_log::write<app_log::Level::error>("event=MQTT_START_FAILED code=%d\n", result);
        return;
    }
    auto* context = static_cast<mbedtls_ssl_context*>(altcp_tls_context(client->conn));
    if (context == nullptr || config::tls_server_name[0] == '\0' ||
        mbedtls_ssl_set_hostname(context, config::tls_server_name) != 0) {
        app_log::write<app_log::Level::error>("event=TLS_HOSTNAME_SETUP_FAILED\n");
        disconnect();
        return;
    }
    mbedtls_ssl_conf_dbg(const_cast<mbedtls_ssl_config*>(context->conf), tls_debug, nullptr);
    app_log::write<app_log::Level::info>("event=MQTT_TLS_CONNECTING\n");
}

}
