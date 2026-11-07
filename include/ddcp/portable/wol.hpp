#pragma once

#include <cstddef>
#include <cstdint>

namespace wol {

inline constexpr std::size_t packet_size = 102;

inline int hex_value(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

inline bool parse_mac(const char *value, std::uint8_t out[6]) {
    if (value == nullptr)
        return false;
    int index = 0;
    for (int group = 0; group < 6; ++group) {
        int high = hex_value(*value++);
        if (high < 0)
            return false;
        int low = hex_value(*value++);
        if (low < 0)
            return false;
        out[index++] = static_cast<std::uint8_t>((high << 4) | low);
        if (group < 5) {
            char separator = *value++;
            if (separator != ':' && separator != '-')
                return false;
        }
    }
    return *value == '\0';
}

inline void build_magic_packet(const std::uint8_t mac[6], std::uint8_t out[packet_size]) {
    for (std::size_t i = 0; i < 6; ++i)
        out[i] = 0xFF;
    for (std::size_t i = 0; i < 16; ++i) {
        for (std::size_t j = 0; j < 6; ++j)
            out[6 + i * 6 + j] = mac[j];
    }
}

} // namespace wol
