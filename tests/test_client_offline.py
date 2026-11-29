import contextlib
import io
import json
import ssl
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import command_client


def main():
    for scenario in ("success", "failed_event", "rejected_event", "timeout", "wrong_id", "retained", "connack_denied", "suback_denied",
                     "wrong_target", "bool_schema", "duplicate_suback", "subscribe_error", "publish_error"):
        published = []
        timeline = []

        class Client:
            def __init__(self, *args, **kwargs):
                assert kwargs["reconnect_on_failure"] is False

            def username_pw_set(self, *args):
                pass

            def tls_set_context(self, context):
                assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname

            def connect(self, *args, **kwargs):
                timeline.append("connect")

            def subscribe(self, topic, qos):
                assert qos == 1
                timeline.append("subscribe")
                if scenario == "subscribe_error":
                    return (1, None)
                self.on_subscribe(self, None, 1, [types.SimpleNamespace(is_failure=scenario == "suback_denied")], None)
                if scenario == "duplicate_suback":
                    self.on_subscribe(self, None, 1, [types.SimpleNamespace(is_failure=False)], None)
                return (0, 1)

            def publish(self, topic, payload, qos, retain):
                assert qos == 1 and not retain
                assert timeline[-1] == "subscribe"
                timeline.append("publish")
                published.append(json.loads(payload))
                return types.SimpleNamespace(rc=1 if scenario == "publish_error" else 0)

            def loop_start(self):
                self.on_connect(self, None, None, types.SimpleNamespace(is_failure=scenario == "connack_denied"), None)
                if not published or scenario in ("timeout", "publish_error"):
                    return
                event = dict(published[-1], status="MAGIC_PACKET_SENT", result_code="OK")
                if scenario == "failed_event":
                    event.update(status="FAILED", result_code="NETWORK_ERROR")
                if scenario == "rejected_event":
                    event.update(status="REJECTED", result_code="UNKNOWN_TARGET")
                if scenario == "wrong_target":
                    event["target_id"] = "other"
                if scenario == "bool_schema":
                    event["schema_version"] = True
                if scenario == "wrong_id":
                    event["command_id"] = "unrelated"
                message = types.SimpleNamespace(topic="ddcp/v1/gateways/gw/events", retain=scenario == "retained",
                                                payload=json.dumps(event).encode())
                self.on_message(self, None, message)

            def disconnect(self):
                pass

            def loop_stop(self):
                pass

        mock = types.ModuleType("paho.mqtt.client")
        mock.Client = Client
        mock.MQTT_ERR_SUCCESS = 0
        mock.CallbackAPIVersion = types.SimpleNamespace(VERSION2=2)
        modules = {"paho": types.ModuleType("paho"), "paho.mqtt": types.ModuleType("paho.mqtt"), "paho.mqtt.client": mock}
        with tempfile.TemporaryDirectory(prefix="ddcp-verify-") as directory:
            config = Path(directory) / "client.json"
            config.write_text(json.dumps(dict(gateway_id="gw", target_id="pc", host="unused.invalid",
                                              username="example", password="example", ca_file="unused")))
            output = io.StringIO()
            argv = ["client", "--config", str(config), "--timeout", "0.01"]
            with patch.dict(sys.modules, modules), patch.object(sys, "argv", argv), \
                    patch.object(command_client, "client_context", lambda _: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)), \
                    contextlib.redirect_stdout(output):
                code = command_client.main()
            result = json.loads(output.getvalue())
            statuses = {"success": "MAGIC_PACKET_SENT", "duplicate_suback": "MAGIC_PACKET_SENT",
                        "failed_event": "FAILED", "rejected_event": "REJECTED"}
            assert code == {"MAGIC_PACKET_SENT": 0, "FAILED": 3, "REJECTED": 4}.get(
                result["status"], 2)
            assert result["status"] == statuses.get(scenario, "UNKNOWN")
            assert len(published) <= 1
            assert "password" not in output.getvalue()
            print(scenario + " PASS")
    print("PASS: thirteen offline client scenarios; no network, no application retry")


if __name__ == "__main__":
    main()
