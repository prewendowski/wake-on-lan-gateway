#pragma once

#include <cstdio>

namespace app_log {

enum class Level { debug, info, warn, error };

inline const char* level_name(Level level) {
    switch (level) {
        case Level::debug: return "DEBUG";
        case Level::info: return "INFO";
        case Level::warn: return "WARN";
        case Level::error: return "ERROR";
    }
    return "INFO";
}

inline void write(Level level, const char* event) {
    std::printf("[%s] event=%s\n", level_name(level), event);
}

inline void write(Level level, const char* event, const char* command_id) {
    std::printf("[%s] event=%s command_id=%s\n", level_name(level), event, command_id);
}

}
