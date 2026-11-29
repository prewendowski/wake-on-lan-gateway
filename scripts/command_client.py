import argparse
import json
import math
import threading
import uuid
from pathlib import Path

from mqtt_tls import client_context


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be positive")
    config = json.loads(Path(args.config).read_text())
    gateway = config["gateway_id"]
    for value in (gateway, config["target_id"]):
        if not isinstance(value, str) or not 1 <= len(value) <= 64 or any(
                ord(c) < 32 or ord(c) > 126 or c in "/+#" for c in value):
            parser.error("IDs must be 1-64 printable ASCII characters without /+#")
    request = {
        "schema_version": 1,
        "command_id": "cmd-" + uuid.uuid4().hex,
        "gateway_id": gateway,
        "target_id": config["target_id"],
        "operation": "network.wake",
        "args": {},
    }
    payload = json.dumps(request, separators=(",", ":"))
    if len(payload.encode()) > 512:
        parser.error("request exceeds 512 bytes")
    if args.dry_run:
        print(payload)
        return 0
    import paho.mqtt.client as mqtt

    completed = threading.Event()
    outcome = {"event": None}
    published = False
    events_topic = f"ddcp/v1/gateways/{gateway}/events"
    commands_topic = f"ddcp/v1/gateways/{gateway}/commands"
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=config.get("client_id", "example_client"),
                         reconnect_on_failure=False)
    client.username_pw_set(config["username"], config["password"])
    client.tls_set_context(client_context(config["ca_file"]))

    def on_connect(connection, userdata, flags, reason, properties):
        if reason.is_failure:
            completed.set()
            return
        result, _ = connection.subscribe(events_topic, qos=1)
        if result != mqtt.MQTT_ERR_SUCCESS:
            completed.set()

    def on_subscribe(connection, userdata, mid, reasons, properties):
        nonlocal published
        if published or completed.is_set():
            return
        if not reasons or any(reason.is_failure for reason in reasons):
            completed.set()
            return
        published = True
        publication = connection.publish(commands_topic, payload, qos=1, retain=False)
        if publication.rc != mqtt.MQTT_ERR_SUCCESS:
            completed.set()

    def on_message(connection, userdata, message):
        try:
            event = json.loads(message.payload)
        except (ValueError, UnicodeError):
            return
        if not isinstance(event, dict):
            return
        if (message.topic == events_topic and not message.retain
                and event.get("command_id") == request["command_id"]
                and event.get("gateway_id") == gateway
                and event.get("target_id") == request["target_id"]
                and type(event.get("schema_version")) is int
                and event.get("schema_version") == 1
                and event.get("status") in ("MAGIC_PACKET_SENT", "FAILED", "REJECTED")):
            outcome["event"] = event
            completed.set()

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.connect_timeout = args.timeout
    try:
        client.connect(config["host"], config.get("port", 8883), keepalive=30)
        client.loop_start()
        completed.wait(args.timeout)
    except (OSError, ValueError):
        pass
    finally:
        client.disconnect()
        client.loop_stop()
    event = outcome["event"]
    print(json.dumps(event if event is not None else {
        "command_id": request["command_id"], "status": "UNKNOWN"
    }))
    if event is None:
        return 2
    return {"MAGIC_PACKET_SENT": 0, "FAILED": 3, "REJECTED": 4}[event["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
