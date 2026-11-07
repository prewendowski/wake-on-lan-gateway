#include "app_log.hpp"
#include "config.hpp"
#include "network.hpp"
#include "mqtt_spike.hpp"
#include "wol.hpp"

#include <pico/stdlib.h>

int main() {
    stdio_init_all();
    sleep_ms(1000);

    app_log::write<app_log::Level::info>("event=BOOT\n");
    app_log::write<app_log::Level::info>("event=CONFIG gateway=%s version=%s\n", config::gateway_id,
                                         config::build_version);

    std::uint8_t mac[6] = {};
    std::uint8_t packet[wol::packet_size] = {};
    if (wol::parse_mac(config::target_mac, mac)) {
        wol::build_magic_packet(mac, packet);
        app_log::write<app_log::Level::info>("event=WOL_PACKET_READY bytes=%zu\n", wol::packet_size);
    } else {
        app_log::write<app_log::Level::error>("event=INVALID_TARGET_MAC\n");
        for (;;) sleep_ms(1000);
    }

    tls_time::initialize();
    network::run(mqtt_spike::tick, mqtt_spike::disconnect);
}
