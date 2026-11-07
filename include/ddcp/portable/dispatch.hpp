#pragma once

#include "command.hpp"
#include "validation.hpp"
#include "wol.hpp"

namespace dispatch {

struct CommandEvent {
    const char *status;
    const char *result_code;
};

inline CommandEvent rejected_for(command::ParseResult result) {
    switch (result) {
    case command::ParseResult::unsupported_schema:
        return {"REJECTED", "UNSUPPORTED_SCHEMA"};
    case command::ParseResult::ok:
        return {"PACKET_READY", "OK"};
    case command::ParseResult::too_large:
    case command::ParseResult::invalid_payload:
    case command::ParseResult::missing_field:
        return {"REJECTED", "INVALID_PAYLOAD"};
    }
    return {"REJECTED", "INTERNAL_ERROR"};
}

inline CommandEvent send_result(bool sent) {
    return sent ? CommandEvent{"MAGIC_PACKET_SENT", "OK"}
                : CommandEvent{"FAILED", "NETWORK_ERROR"};
}

inline CommandEvent handle(const validation::CommandDecision &decision,
                           std::uint8_t packet[wol::packet_size]) {
    switch (decision.code) {
    case validation::DecisionCode::ok:
        break;
    case validation::DecisionCode::unknown_gateway:
        return {"REJECTED", "UNKNOWN_GATEWAY"};
    case validation::DecisionCode::unknown_target:
        return {"REJECTED", "UNKNOWN_TARGET"};
    case validation::DecisionCode::unknown_operation:
        return {"REJECTED", "UNKNOWN_OPERATION"};
    }
    wol::build_magic_packet(decision.mac, packet);
    return {"PACKET_READY", "OK"};
}

} // namespace dispatch
