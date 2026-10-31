#include "app_log.hpp"
#include "config.hpp"
#include "wol.hpp"

#include <pico/stdlib.h>

int main() {
    stdio_init_all();
    sleep_ms(1000);

    app_log::write(app_log::Level::info, "BOOT");
    std::printf("[%s] event=CONFIG gateway=%s version=%s\n", app_log::level_name(app_log::Level::info),
                config::gateway_id, config::build_version);

    std::uint8_t mac[6] = {};
    std::uint8_t packet[wol::packet_size] = {};
    if (wol::parse_mac(config::target_mac, mac)) {
        wol::build_magic_packet(mac, packet);
        std::printf("[%s] event=WOL_PACKET_READY bytes=%d\n",
                    app_log::level_name(app_log::Level::info), wol::packet_size);
    } else {
        app_log::write(app_log::Level::error, "INVALID_TARGET_MAC");
    }

    for (;;) {
        tight_loop_contents();
    }
}
