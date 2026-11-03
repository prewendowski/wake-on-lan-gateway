#pragma once

#include <cstdarg>
#include <cstdio>
#include <ctime>

#include "tls_time.hpp"

namespace app_log {

enum class Level { debug, info, warn, error };

inline constexpr Level min_level = Level::debug;

inline const char* level_name(Level level) {
    switch (level) {
        case Level::debug: return "DEBUG";
        case Level::info: return "INFO";
        case Level::warn: return "WARN";
        case Level::error: return "ERROR";
    }
    return "INFO";
}

template <Level level>
inline void write(const char* fmt, ...) {
    if constexpr (static_cast<int>(level) >= static_cast<int>(min_level)) {
        char buffer[256];
        std::va_list args;
        va_start(args, fmt);
        std::vsnprintf(buffer, sizeof(buffer), fmt, args);
        va_end(args);
        if (tls_time::ready()) {
            const std::time_t timestamp = tls_time::now(nullptr);
            std::tm broken_down = {};
            gmtime_r(&timestamp, &broken_down);
            std::printf("%04d-%02d-%02d %02d:%02d:%02d [%s] %s", broken_down.tm_year + 1900,
                        broken_down.tm_mon + 1, broken_down.tm_mday, broken_down.tm_hour,
                        broken_down.tm_min, broken_down.tm_sec, level_name(level), buffer);
        } else {
            std::printf("[%s] %s", level_name(level), buffer);
        }
    }
}

}
