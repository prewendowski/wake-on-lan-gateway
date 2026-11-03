import argparse
import configparser
import json
from pathlib import Path
import re


def replace_once(pattern, replacement, text, what):
    result, count = re.subn(pattern, replacement, text, flags=re.DOTALL)
    if count != 1:
        raise ValueError(f"{what} template not found (matches: {count})")
    return result


def generate(source, template):
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(source)
    sections = [name for name in config.sections() if name.startswith("wifi.")]
    if not sections or any(name not in {"wifi.1", "wifi.2", "wifi.3"} for name in sections):
        raise ValueError("Expected one to three numbered Wi-Fi sections")
    sections.sort(key=lambda name: int(name.split(".")[1]))
    if sections != [f"wifi.{i + 1}" for i in range(len(sections))]:
        raise ValueError("Wi-Fi section numbers must start at 1 without gaps")
    networks = []
    for section in sections:
        ssid = config[section]["ssid"]
        password = config[section]["password"]
        if len(ssid.encode("utf-8")) > 32 or len(password.encode("utf-8")) > 63:
            raise ValueError("Wi-Fi field exceeds supported length")
        if "\0" in ssid or "\0" in password:
            raise ValueError("Wi-Fi fields must not contain NUL")
        networks.append("    {" + json.dumps(ssid) + ", " + json.dumps(password) + "},")
    while len(networks) < 3:
        networks.append('    {"", ""},')
    result = replace_once(
        r"(inline constexpr WifiNetwork wifi_networks\[\] = \{)\n.*?\n\};",
        lambda match: match[1] + "\n" + "\n".join(networks) + "\n};",
        template,
        "Wi-Fi",
    )
    host = config.get("broker", "broker_host", fallback="broker.example.invalid")
    fields = {
        "gateway_id": config["project"]["gateway_id"],
        "target_id": config["target"]["target_id"],
        "target_mac": config["target"]["wired_mac"],
        "broker_host": host,
        "mqtt_username": config.get("broker", "username", fallback=""),
        "mqtt_password": config.get("broker", "password", fallback=""),
        "tls_server_name": config.get("broker", "tls_server_name", fallback=host),
        "ntp_server": config.get("broker", "ntp_server", fallback="pool.ntp.org"),
    }
    for field, value in fields.items():
        result = replace_once(
            r"(inline constexpr const char\* " + field + r" = )[^;]+;",
            lambda match: match[1] + json.dumps(value) + ";",
            result,
            field,
        )
    port = config.getint("broker", "broker_port", fallback=8883)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid broker port")
    result = replace_once(
        r"broker_port = \d+;",
        f"broker_port = {port};",
        result,
        "broker_port",
    )
    enabled = config.getboolean("broker", "mqtt_enabled", fallback=False)
    result = replace_once(
        r"mqtt_enabled = (?:true|false);",
        f"mqtt_enabled = {str(enabled).lower()};",
        result,
        "mqtt_enabled",
    )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.conf")
    parser.add_argument("--template", default="cmake/config.hpp.in")
    parser.add_argument("--output", default="build/generated/config.hpp")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = root / config_path
    template_path = Path(args.template)
    if not template_path.is_absolute():
        template_path = root / template_path
    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = root / output_path
    try:
        result = generate(config_path.read_text(), template_path.read_text())
    except (ValueError, KeyError, configparser.Error, OSError):
        raise SystemExit("Invalid local configuration; private header not generated") from None
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.touch(mode=0o600, exist_ok=True)
    output_path.chmod(0o600)
    output_path.write_text(result)
    print("Private configuration generated; credentials omitted.")


if __name__ == "__main__":
    main()
