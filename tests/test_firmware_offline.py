import json
import subprocess
import tempfile
from pathlib import Path

from cases import cases


def main():
    root = Path(__file__).resolve().parents[1]
    vectors = cases("YOUR_GATEWAY_ID", "YOUR_TARGET_ID", "offline")
    checks = []
    for case in vectors:
        literal = json.dumps(case["payload"])
        checks.append("check(" + literal + ", " + json.dumps(case["code"]) + ");")
    source = r'''
#include "command.hpp"
#include "command_event.hpp"
#include "dispatch.hpp"
#include "message_assembly.hpp"
#include <cassert>
#include <cstring>
#include <random>
#include <string>
#include <iostream>
void check(const std::string& payload, const char* expected) {
    command::ParsedCommand parsed;
    const auto parsed_result = command::parse(payload.data(), payload.size(), parsed);
    const validation::Allowlist allowlist{{{"YOUR_TARGET_ID", "AA:BB:CC:DD:EE:FF"}}, 1};
    std::uint8_t packet[wol::packet_size] = {};
    auto event = dispatch::rejected_for(parsed_result);
    if (parsed_result == command::ParseResult::ok) {
        event = dispatch::handle(validation::decide(parsed, "YOUR_GATEWAY_ID", allowlist), packet);
    }
    const char* code = parsed_result == command::ParseResult::too_large ? "COMMAND_OVERSIZE" : event.result_code;
    if (std::strcmp(code, expected) != 0) {
        std::cerr << "expected=" << expected << " actual=" << code << '\n';
        std::abort();
    }
    if (std::strcmp(expected, "OK") != 0) {
        for (auto byte : packet) assert(byte == 0);
    } else {
        for (int i = 0; i < 6; ++i) assert(packet[i] == 255);
        const std::uint8_t mac[] = {0xaa,0xbb,0xcc,0xdd,0xee,0xff};
        for (int i = 0; i < 16; ++i) assert(std::memcmp(packet + 6 + i * 6, mac, 6) == 0);
    }
    if (payload.size() <= command::max_message_bytes) {
        for (std::size_t split = 0; split <= payload.size(); ++split) {
            message_assembly::Buffer buffer;
            assert(buffer.begin(payload.size()));
            assert(buffer.append(payload.data(), split, false) == message_assembly::Result::pending);
            assert(buffer.append(payload.data()+split, payload.size()-split, true) == message_assembly::Result::complete);
            assert(std::memcmp(buffer.data, payload.data(), payload.size()) == 0);
        }
    }
}
int main() {
CHECKS
    command::ParsedCommand parsed;
    std::mt19937 random(134);
    for (int i = 0; i < 10000; ++i) {
        std::string input(random()%514, '\0');
        for (auto& c : input) c = static_cast<char>(random());
        command::parse(input.data(), input.size(), parsed);
    }
    char output[640];
    std::strcpy(parsed.command_id, "quote\"slash\\");
    std::strcpy(parsed.target_id, "pc");
    assert(command_event::encode(parsed, "gw", "FAILED", "NETWORK_ERROR", output, sizeof(output)) > 0);
    std::cout << output << '\n';
    assert(command_event::encode(parsed, "gw", "FAILED", "NETWORK_ERROR", output, 4) == -1);
    message_assembly::Buffer buffer;
    assert(!buffer.begin(0));
    assert(!buffer.begin(513));
    assert(buffer.begin(2));
    assert(buffer.append("x", 1, true) == message_assembly::Result::rejected);
    assert(buffer.begin(1));
    assert(buffer.append("xx", 2, true) == message_assembly::Result::rejected);
    assert(buffer.begin(1));
    buffer.reset();
    assert(buffer.append("x", 1, true) == message_assembly::Result::rejected);
}
'''.replace("CHECKS", "\n".join(checks))
    with tempfile.TemporaryDirectory(prefix="ddcp-verify-") as directory:
        cpp = Path(directory) / "check.cpp"
        binary = Path(directory) / "check"
        cpp.write_text(source)
        subprocess.run(["g++", "-std=c++23", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined",
                        "-I", str(root / "include"),
                        str(cpp), "-o", str(binary)], check=True)
        result = subprocess.run([str(binary)], check=True, stdout=subprocess.PIPE, text=True)
        assert json.loads(result.stdout)["command_id"] == 'quote"slash\\'
    print(f"PASS: {len(vectors)} shared cases, all two-fragment splits, boundaries, 10000 fuzz inputs, JSON encoding; ASan/UBSan")


if __name__ == "__main__":
    main()
