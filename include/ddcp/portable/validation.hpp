#pragma once

#include "command.hpp"
#include "wol.hpp"

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace validation {

inline constexpr std::size_t max_targets = 8;

struct TargetEntry {
    const char *target_id;
    const char *target_mac;
};

struct Allowlist {
    TargetEntry entries[max_targets];
    std::size_t count = 0;
};

enum class DecisionCode {
    ok,
    unknown_gateway,
    unknown_target,
    unknown_operation,
};

struct CommandDecision {
    DecisionCode code = DecisionCode::ok;
    std::uint8_t mac[6] = {};
};

inline bool operation_is_wake(const char *operation) {
    return std::strcmp(operation, "network.wake") == 0;
}

inline CommandDecision decide(const command::ParsedCommand &parsed, const char *expected_gateway,
                              const Allowlist &allowlist) {
    CommandDecision decision;
    if (std::strcmp(parsed.gateway_id, expected_gateway) != 0) {
        decision.code = DecisionCode::unknown_gateway;
        return decision;
    }
    if (!operation_is_wake(parsed.operation)) {
        decision.code = DecisionCode::unknown_operation;
        return decision;
    }
    for (std::size_t i = 0; i < allowlist.count; ++i) {
        if (std::strcmp(parsed.target_id, allowlist.entries[i].target_id) == 0) {
            if (!wol::parse_mac(allowlist.entries[i].target_mac, decision.mac)) {
                decision.code = DecisionCode::unknown_target;
            }
            return decision;
        }
    }
    decision.code = DecisionCode::unknown_target;
    return decision;
}

} // namespace validation
