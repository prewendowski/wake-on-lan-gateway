import argparse
import configparser
import hashlib
import os
import sys
import tempfile
from pathlib import Path
import re


def cpp_string(value):
    if "\0" in value:
        raise ValueError("Configuration fields must not contain NUL")
    encoded = []
    for byte in value.encode("utf-8"):
        if 32 <= byte <= 126 and byte not in (34, 92):
            encoded.append(chr(byte))
        else:
            encoded.append("\\" + format(byte, "03o"))
    return '"' + "".join(encoded) + '"'


def validate_id(value):
    if not 1 <= len(value) <= 64 or any(
            ord(c) < 32 or ord(c) > 126 or c in "/+#" for c in value):
        raise ValueError("IDs must be 1-64 printable ASCII characters without /+#")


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
        if not isinstance(ssid, str) or not 1 <= len(ssid.encode("utf-8")) <= 32:
            raise ValueError("Wi-Fi SSID must be 1-32 UTF-8 bytes")
        if not isinstance(password, str) or not 8 <= len(password.encode("utf-8")) <= 63:
            raise ValueError("Wi-Fi password must be 8-63 UTF-8 bytes")
        if "\0" in ssid or "\0" in password:
            raise ValueError("Wi-Fi fields must not contain NUL")
        networks.append("    {" + cpp_string(ssid) + ", " + cpp_string(password) + "},")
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
    validate_id(fields["gateway_id"])
    validate_id(fields["target_id"])
    if not re.fullmatch(r"[0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}", fields["target_mac"]):
        raise ValueError("Invalid wired MAC")
    for field in ("broker_host", "tls_server_name", "ntp_server"):
        if not fields[field] or any(ord(c) <= 32 or ord(c) >= 127 for c in fields[field]):
            raise ValueError("Invalid server name")
    enabled = config.getboolean("broker", "mqtt_enabled", fallback=True)
    if enabled and (
            not fields["mqtt_username"] or not fields["mqtt_password"]):
        raise ValueError("Enabled MQTT requires credentials")
    for field, value in fields.items():
        result = replace_once(
            r"(inline constexpr const char\* " + field + r" = )[^;]+;",
            lambda match: match[1] + cpp_string(value) + ";",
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
    result = replace_once(
        r"mqtt_enabled = (?:true|false);",
        f"mqtt_enabled = {str(enabled).lower()};",
        result,
        "mqtt_enabled",
    )
    return result


def write_private(path, content):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent,
                                         prefix=".config-", delete=False) as stream:
            temporary = Path(stream.name)
            os.chmod(temporary, 0o600)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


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
        source = config_path.read_text(encoding="utf-8")
        template = template_path.read_text(encoding="utf-8")
    except OSError as error:
        raise SystemExit(f"Cannot read configuration or template: {error.strerror}") from None
    try:
        result = generate(source, template).encode("utf-8")
    except configparser.Error:
        raise SystemExit("Invalid INI syntax in local configuration") from None
    except KeyError:
        raise SystemExit("A required configuration section or field is missing") from None
    except ValueError as error:
        # Only expose messages generated by our own validation, never input values.
        message = str(error)
        known = (
            "Configuration fields must not contain NUL",
            "IDs must be 1-64 printable ASCII characters without /+#",
            "Expected one to three numbered Wi-Fi sections",
            "Wi-Fi section numbers must start at 1 without gaps",
            "Wi-Fi SSID must be 1-32 UTF-8 bytes",
            "Wi-Fi password must be 8-63 UTF-8 bytes",
            "Wi-Fi fields must not contain NUL",
            "Invalid wired MAC",
            "Invalid server name",
            "Enabled MQTT requires credentials",
            "Invalid broker port",
        )
        if message not in known:
            message = "Invalid configuration value or incompatible template"
        raise SystemExit(message) from None

    output_path.parent.mkdir(parents=True, exist_ok=True)
    hash_path = output_path.with_name(output_path.name + ".sha256")
    existing = output_path.read_bytes() if output_path.exists() else None
    saved_hash = hash_path.read_text(encoding="ascii").strip() if hash_path.exists() else None
    if existing is not None and saved_hash is not None:
        if hashlib.sha256(existing).hexdigest() != saved_hash:
            print("WARNING: generated config.hpp was modified manually; "
                  "changes will be overwritten.", file=sys.stderr)
    if existing != result:
        write_private(output_path, result)
    new_hash = hashlib.sha256(result).hexdigest()
    if saved_hash != new_hash:
        write_private(hash_path, (new_hash + "\n").encode("ascii"))
    print("Private configuration generated; credentials omitted.")


if __name__ == "__main__":
    main()
