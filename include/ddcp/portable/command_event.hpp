#pragma once

#include "command.hpp"

#include <cstdio>

namespace command_event {

inline bool escape(const char *input, char *output, std::size_t capacity) {
    std::size_t used = 0;
    for (; *input; ++input) {
        const auto value = static_cast<unsigned char>(*input);
        if (value < 32 || value > 126)
            return false;
        if (*input == '"' || *input == '\\') {
            if (used + 1 >= capacity)
                return false;
            output[used++] = '\\';
        }
        if (used + 1 >= capacity)
            return false;
        output[used++] = *input;
    }
    if (used >= capacity)
        return false;
    output[used] = '\0';
    return true;
}

inline int encode(const command::ParsedCommand &parsed, const char *gateway, const char *status,
                  const char *code, char *output, std::size_t capacity) {
    char id[129], target[129], gateway_id[129];
    if (parsed.command_id[0] == '\0' || !escape(parsed.command_id, id, sizeof(id)) ||
        !escape(parsed.target_id, target, sizeof(target)) ||
        !escape(gateway, gateway_id, sizeof(gateway_id)))
        return -1;
    const int length =
        std::snprintf(output, capacity,
                      "{\"schema_version\":1,\"command_id\":\"%s\",\"gateway_id\":\"%s\","
                      "\"target_id\":\"%s\",\"status\":\"%s\",\"result_code\":\"%s\"}",
                      id, gateway_id, target, status, code);
    return length > 0 && static_cast<std::size_t>(length) < capacity ? length : -1;
}

} // namespace command_event
