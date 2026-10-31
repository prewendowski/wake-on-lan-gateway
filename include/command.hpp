#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace command {

inline constexpr std::size_t max_message_bytes = 512;
inline constexpr std::size_t max_field_bytes = 64;
inline constexpr std::int64_t supported_schema_version = 1;

struct ParsedCommand {
    std::int64_t schema_version = 0;
    char command_id[max_field_bytes + 1] = {};
    char gateway_id[max_field_bytes + 1] = {};
    char target_id[max_field_bytes + 1] = {};
    char operation[max_field_bytes + 1] = {};
};

enum class ParseResult {
    ok,
    too_large,
    invalid_payload,
    unsupported_schema,
    missing_field,
};

namespace detail {

struct Reader {
    const char* current;
    const char* end;

    bool done() const { return current >= end; }

    void skip_space() {
        while (!done() && (*current == ' ' || *current == '\t' || *current == '\n' || *current == '\r')) {
            ++current;
        }
    }

    bool consume(char expected) {
        skip_space();
        if (done() || *current != expected) return false;
        ++current;
        return true;
    }

    bool literal(const char* text) {
        for (const char* c = text; *c != '\0'; ++c) {
            if (done() || *current != *c) return false;
            ++current;
        }
        return true;
    }
};

inline bool read_string(Reader& reader, char* out, std::size_t capacity) {
    if (!reader.consume('"')) return false;
    std::size_t length = 0;
    while (!reader.done()) {
        char c = *reader.current;
        if (c == '"') {
            ++reader.current;
            out[length] = '\0';
            return true;
        }
        if (c < 0x20 || c == '\\' || length + 1 >= capacity) return false;
        out[length++] = c;
        ++reader.current;
    }
    return false;
}

inline bool skip_string(Reader& reader) {
    if (!reader.consume('"')) return false;
    while (!reader.done()) {
        char c = *reader.current++;
        if (c == '"') return true;
        if (static_cast<unsigned char>(c) < 0x20) return false;
    }
    return false;
}

inline bool skip_value(Reader& reader) {
    reader.skip_space();
    if (reader.done()) return false;
    char c = *reader.current;
    if (c == '"') return skip_string(reader);
    if (c == '{' || c == '[') {
        const char open = c;
        const char close = (c == '{') ? '}' : ']';
        int depth = 0;
        while (!reader.done()) {
            char current = *reader.current;
            if (current == '"') {
                if (!skip_string(reader)) return false;
                continue;
            }
            ++reader.current;
            if (current == open) ++depth;
            if (current == close && --depth == 0) return true;
        }
        return false;
    }
    if (c == 't') return reader.literal("true");
    if (c == 'f') return reader.literal("false");
    if (c == 'n') return reader.literal("null");
    if (c == '-' || (c >= '0' && c <= '9')) {
        bool digits = false;
        while (!reader.done()) {
            char current = *reader.current;
            if (current >= '0' && current <= '9') {
                digits = true;
                ++reader.current;
            } else if (current == '-' || current == '+' || current == '.' || current == 'e' || current == 'E') {
                ++reader.current;
            } else {
                break;
            }
        }
        return digits;
    }
    return false;
}

inline bool read_number(Reader& reader, std::int64_t& out) {
    reader.skip_space();
    bool negative = false;
    if (!reader.done() && *reader.current == '-') {
        negative = true;
        ++reader.current;
    }
    std::int64_t value = 0;
    bool digits = false;
    while (!reader.done() && *reader.current >= '0' && *reader.current <= '9') {
        value = value * 10 + (*reader.current - '0');
        if (value > 99999999999LL) return false;
        digits = true;
        ++reader.current;
    }
    if (!digits) return false;
    out = negative ? -value : value;
    return true;
}

inline bool assign_field(const char* key, Reader& reader, ParsedCommand& out) {
    if (std::strcmp(key, "schema_version") == 0) return read_number(reader, out.schema_version);
    if (std::strcmp(key, "command_id") == 0) return read_string(reader, out.command_id, max_field_bytes + 1);
    if (std::strcmp(key, "gateway_id") == 0) return read_string(reader, out.gateway_id, max_field_bytes + 1);
    if (std::strcmp(key, "target_id") == 0) return read_string(reader, out.target_id, max_field_bytes + 1);
    if (std::strcmp(key, "operation") == 0) return read_string(reader, out.operation, max_field_bytes + 1);
    return skip_value(reader);
}

}

inline ParseResult parse(const char* data, std::size_t length, ParsedCommand& out) {
    if (length > max_message_bytes) return ParseResult::too_large;
    if (data == nullptr || length == 0) return ParseResult::invalid_payload;

    out = ParsedCommand{};
    detail::Reader reader{data, data + length};

    if (!reader.consume('{')) return ParseResult::invalid_payload;
    reader.skip_space();
    if (!reader.done() && *reader.current == '}') return ParseResult::invalid_payload;

    while (true) {
        char key[32] = {};
        if (!detail::read_string(reader, key, sizeof(key))) return ParseResult::invalid_payload;
        if (!reader.consume(':')) return ParseResult::invalid_payload;
        if (!detail::assign_field(key, reader, out)) return ParseResult::invalid_payload;
        if (!reader.consume(',')) break;
    }
    if (!reader.consume('}')) return ParseResult::invalid_payload;
    reader.skip_space();
    if (!reader.done()) return ParseResult::invalid_payload;

    if (out.schema_version != supported_schema_version) return ParseResult::unsupported_schema;
    if (out.command_id[0] == '\0' || out.gateway_id[0] == '\0' || out.target_id[0] == '\0' ||
        out.operation[0] == '\0') {
        return ParseResult::missing_field;
    }
    return ParseResult::ok;
}

}
