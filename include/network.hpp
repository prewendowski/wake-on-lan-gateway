#pragma once

#include "app_log.hpp"
#include "config.hpp"

#include <pico/cyw43_arch.h>
#include <pico/stdlib.h>
#include <lwip/dns.h>
#include <lwip/ip_addr.h>
#include <lwip/netif.h>

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <iterator>

namespace network {

inline constexpr std::uint32_t connect_timeout_ms = 15000;
inline constexpr std::uint32_t retry_delay_ms = 2000;
inline constexpr std::uint32_t dns_retry_delay_ms = 5000;

struct DnsState {
    bool pending = false;
    bool resolved = false;
    ip_addr_t address = {};
    absolute_time_t retry_at = nil_time;
};

inline DnsState dns_state;

inline const char* link_name(int status) {
    switch (status) {
        case CYW43_LINK_DOWN: return "DOWN";
        case CYW43_LINK_JOIN: return "JOIN";
        case CYW43_LINK_NOIP: return "NOIP";
        case CYW43_LINK_UP: return "UP";
        case CYW43_LINK_FAIL: return "FAIL";
        case CYW43_LINK_NONET: return "NONET";
        case CYW43_LINK_BADAUTH: return "BADAUTH";
        default: return "UNKNOWN";
    }
}

inline void report_link(std::size_t index, absolute_time_t started) {
    const int wifi = cyw43_wifi_link_status(&cyw43_state, CYW43_ITF_STA);
    const int tcpip = cyw43_tcpip_link_status(&cyw43_state, CYW43_ITF_STA);
    app_log::write<app_log::Level::debug>(
        "event=WIFI_LINK network=%u wifi=%d wifi_state=%s tcpip=%d tcpip_state=%s elapsed_ms=%lld\n",
        static_cast<unsigned>(index + 1), wifi, link_name(wifi), tcpip, link_name(tcpip),
        static_cast<long long>(absolute_time_diff_us(started, get_absolute_time()) / 1000));
}

inline int connect_debug(std::size_t index) {
    const auto started = get_absolute_time();
    const auto& candidate = config::wifi_networks[index];
    const int result = cyw43_arch_wifi_connect_async(
        candidate.ssid, candidate.password, CYW43_AUTH_WPA2_AES_PSK);
    app_log::write<app_log::Level::debug>(
        "event=WIFI_JOIN_START network=%u code=%d auth=WPA2_AES_PSK timeout_ms=%u\n",
        static_cast<unsigned>(index + 1), result, connect_timeout_ms);
    if (result != 0) return result;
    const auto deadline = make_timeout_time_ms(connect_timeout_ms);
    auto report_at = get_absolute_time();
    int previous = 999;
    for (;;) {
        cyw43_arch_poll();
        const int status = cyw43_tcpip_link_status(&cyw43_state, CYW43_ITF_STA);
        if (status != previous || time_reached(report_at)) {
            report_link(index, started);
            previous = status;
            report_at = make_timeout_time_ms(1000);
        }
        if (status == CYW43_LINK_UP) return 0;
        if (status == CYW43_LINK_BADAUTH) return PICO_ERROR_BADAUTH;
        if (status == CYW43_LINK_FAIL) return PICO_ERROR_CONNECT_FAILED;
        if (time_reached(deadline)) return PICO_ERROR_TIMEOUT;
        sleep_ms(20);
    }
}

inline void report_dns() {
    char endpoint[IPADDR_STRLEN_MAX] = {};
    ipaddr_ntoa_r(&dns_state.address, endpoint, sizeof(endpoint));
    app_log::write<app_log::Level::info>("event=DNS_READY host=%s ip=%s port=%u\n",
                                         config::broker_host, endpoint, config::broker_port);
}

inline void wait_ms(std::uint32_t duration) {
    const auto deadline = make_timeout_time_ms(duration);
    while (!time_reached(deadline)) {
        cyw43_arch_poll();
        sleep_ms(20);
    }
}

inline void dns_result(const char*, const ip_addr_t* address, void*) {
    dns_state.pending = false;
    dns_state.resolved = false;
    dns_state.retry_at = make_timeout_time_ms(dns_retry_delay_ms);
    if (cyw43_tcpip_link_status(&cyw43_state, CYW43_ITF_STA) != CYW43_LINK_UP) return;
    if (address == nullptr) {
        app_log::write<app_log::Level::error>("event=DNS_FAILED code=%d\n", ERR_TIMEOUT);
        return;
    }
    dns_state.resolved = true;
    dns_state.address = *address;
    report_dns();
}

inline void resolve_broker() {
    if (dns_state.pending || dns_state.resolved || !time_reached(dns_state.retry_at)) return;
    ip_addr_t address;
    dns_state.pending = true;
    app_log::write<app_log::Level::debug>("event=DNS_QUERY host=%s\n", config::broker_host);
    const err_t result = dns_gethostbyname(config::broker_host, &address, dns_result, nullptr);
    if (result == ERR_OK) {
        dns_result(config::broker_host, &address, nullptr);
    } else if (result != ERR_INPROGRESS) {
        dns_state.pending = false;
        dns_state.retry_at = make_timeout_time_ms(dns_retry_delay_ms);
        app_log::write<app_log::Level::error>("event=DNS_FAILED code=%d\n", result);
    }
}

inline void report_wifi(std::size_t index) {
    char address[IPADDR_STRLEN_MAX] = {};
    ip4addr_ntoa_r(netif_ip4_addr(&cyw43_state.netif[CYW43_ITF_STA]), address, sizeof(address));
    app_log::write<app_log::Level::info>("event=WIFI_READY network=%u ip=%s\n",
                                         static_cast<unsigned>(index + 1), address);
    char mask[IPADDR_STRLEN_MAX] = {};
    char gateway[IPADDR_STRLEN_MAX] = {};
    char server[IPADDR_STRLEN_MAX] = {};
    const auto* interface = &cyw43_state.netif[CYW43_ITF_STA];
    ip4addr_ntoa_r(netif_ip4_netmask(interface), mask, sizeof(mask));
    ip4addr_ntoa_r(netif_ip4_gw(interface), gateway, sizeof(gateway));
    ipaddr_ntoa_r(dns_getserver(0), server, sizeof(server));
    app_log::write<app_log::Level::debug>("event=IP_CONFIG netmask=%s gateway=%s dns=%s\n", mask, gateway,
                                          server);
}

inline bool connect(std::size_t& active_network) {
    bool configured = false;
    for (std::size_t i = 0; i < std::size(config::wifi_networks); ++i) {
        const auto& candidate = config::wifi_networks[i];
        if (candidate.ssid[0] == '\0') continue;
        configured = true;
        app_log::write<app_log::Level::info>("event=WIFI_CONNECTING network=%u\n",
                                             static_cast<unsigned>(i + 1));
        const auto started = get_absolute_time();
        const int result = connect_debug(i);
        if (result == 0) {
            active_network = i;
            report_wifi(i);
            dns_state.resolved = false;
            dns_state.retry_at = get_absolute_time();
            return true;
        }
        app_log::write<app_log::Level::error>("event=WIFI_CONNECT_FAILED network=%u code=%d\n",
                                              static_cast<unsigned>(i + 1), result);
        report_link(i, started);
        const int leave_result = cyw43_wifi_leave(&cyw43_state, CYW43_ITF_STA);
        app_log::write<app_log::Level::debug>("event=WIFI_LEAVE network=%u code=%d retry_delay_ms=%u\n",
                                              static_cast<unsigned>(i + 1), leave_result, retry_delay_ms);
        wait_ms(retry_delay_ms);
    }
    app_log::write<app_log::Level::error>("event=%s\n",
                                          configured ? "WIFI_ALL_FAILED" : "WIFI_CONFIG_EMPTY");
    return false;
}

inline void run(void (*tick)() = nullptr, void (*disconnected)() = nullptr) {
    int result;
    while ((result = cyw43_arch_init()) != 0) {
        app_log::write<app_log::Level::error>("event=WIFI_INIT_FAILED code=%d\n", result);
        sleep_ms(5000);
    }
    cyw43_arch_enable_sta_mode();
    app_log::write<app_log::Level::debug>("event=NETWORK_DEBUG version=t10-debug-1 slots=%u poll_ms=20\n",
                                          static_cast<unsigned>(std::size(config::wifi_networks)));
    std::size_t active_network = 0;
    for (;;) {
        if (!connect(active_network)) {
            wait_ms(dns_retry_delay_ms);
            continue;
        }
        auto report_at = make_timeout_time_ms(10000);
        while (cyw43_tcpip_link_status(&cyw43_state, CYW43_ITF_STA) == CYW43_LINK_UP) {
            resolve_broker();
            if (tick != nullptr) tick();
            if (time_reached(report_at)) {
                report_wifi(active_network);
                if (dns_state.resolved) report_dns();
                report_at = make_timeout_time_ms(10000);
            }
            wait_ms(50);
        }
        app_log::write<app_log::Level::error>("event=WIFI_DISCONNECTED\n");
        if (disconnected != nullptr) disconnected();
        report_link(active_network, get_absolute_time());
        dns_state.resolved = false;
        cyw43_wifi_leave(&cyw43_state, CYW43_ITF_STA);
        wait_ms(retry_delay_ms);
    }
}

}
