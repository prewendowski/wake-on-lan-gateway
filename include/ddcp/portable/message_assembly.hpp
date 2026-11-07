#pragma once

#include "command.hpp"

#include <cstring>

namespace message_assembly {

enum class Result { pending, complete, rejected };

struct Buffer {
    char data[command::max_message_bytes] = {};
    std::size_t expected = 0;
    std::size_t used = 0;
    bool active = false;

    void reset() {
        expected = 0;
        used = 0;
        active = false;
    }

    bool begin(std::size_t total) {
        reset();
        expected = total;
        active = total > 0 && total <= sizeof(data);
        return active;
    }

    Result append(const void *fragment, std::size_t length, bool last) {
        if (!active)
            return Result::rejected;
        if (length > expected - used || (length != 0 && fragment == nullptr)) {
            active = false;
            return Result::rejected;
        }
        if (length != 0)
            std::memcpy(data + used, fragment, length);
        used += length;
        if (!last)
            return Result::pending;
        active = false;
        return used == expected ? Result::complete : Result::rejected;
    }
};

} // namespace message_assembly
