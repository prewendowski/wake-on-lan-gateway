import argparse
import configparser
import json
import math
import os
import re
import select
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

from cases import cases
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from mqtt_tls import client_context


def evidence_ok(results, expected_count, run_error, resets, capture_decoded):
    return (len(results) == expected_count and not run_error and not resets and capture_decoded
            and all(r["uart_ok"] and r["event_ok"] and r.get("pcap_ok", False)
                    for r in results))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--serial", default="/dev/ttyACM0")
    parser.add_argument("--output", required=True)
    parser.add_argument("--pico-ip", required=True)
    parser.add_argument("--capture-interface", required=True)
    parser.add_argument("--timeout", type=float, default=8)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be positive")
    if not config.get("target_mac"):
        firmware_config = configparser.ConfigParser(interpolation=None)
        firmware_config.read(Path(__file__).resolve().parents[1] / "config.conf")
        config["target_mac"] = firmware_config["target"]["wired_mac"]
    if len(bytes.fromhex(config["target_mac"].replace(":", "").replace("-", ""))) != 6:
        parser.error("target_mac must contain six bytes")
    if args.dry_run:
        matrix = cases(config["gateway_id"], config["target_id"], "dry-run")
        print(json.dumps({"cases": len(matrix), "network": False, "serial": False, "capture": False}))
        return 0
    if not config.get("password"):
        parser.error("private client password is missing; edit the config file, not command arguments")
    import paho.mqtt.client as mqtt

    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    prefix = "g34-" + time.strftime("%H%M%S")
    matrix = cases(config["gateway_id"], config["target_id"], prefix)
    (output / "cases.json").write_text(json.dumps(matrix, indent=2))
    records, serial_lines, results = [], [], []
    stop = threading.Event()
    subscribed = threading.Event()
    lock = threading.Lock()
    fd = None
    original = None
    reader = None
    capture = None
    capture_log = None
    client = None
    run_error = False
    cleanup_errors = []

    def cleanup(action):
        try:
            action()
        except Exception as error:
            cleanup_errors.append(type(error).__name__)

    try:
        fd = os.open(args.serial, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        original = termios.tcgetattr(fd)
        settings = termios.tcgetattr(fd)
        settings[0] = settings[1] = settings[3] = 0
        settings[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        settings[4] = settings[5] = termios.B115200
        settings[6][termios.VMIN] = settings[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, settings)

        def serial_reader():
            pending = b""
            with (output / "uart.log").open("w") as log:
                while not stop.is_set():
                    if not select.select([fd], [], [], 0.2)[0]:
                        continue
                    try:
                        data = os.read(fd, 16384)
                    except BlockingIOError:
                        continue
                    if not data:
                        continue
                    log.write(data.decode(errors="replace"))
                    log.flush()
                    pending += data
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        with lock:
                            serial_lines.append((time.time(), line.decode(errors="replace")))

        reader = threading.Thread(target=serial_reader, daemon=True)
        reader.start()
        capture_seconds = math.ceil(60 + len(matrix) * (2 * args.timeout + 3))
        capture_log = (output / "capture.log").open("w")
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id=config.get("client_id", "example_client"), reconnect_on_failure=False)
        client.username_pw_set(config["username"], config["password"])
        client.tls_set_context(client_context(config["ca_file"]))
        topic = f'ddcp/v1/gateways/{config["gateway_id"]}'

        def on_connect(connection, userdata, flags, reason, properties):
            if not reason.is_failure:
                connection.subscribe(topic + "/events", qos=1)

        def on_subscribe(connection, userdata, mid, reasons, properties):
            if reasons and not any(reason.is_failure for reason in reasons):
                subscribed.set()

        def on_message(connection, userdata, message):
            if message.topic != topic + "/events" or message.retain:
                return
            try:
                event = json.loads(message.payload)
            except (ValueError, UnicodeError):
                return
            if isinstance(event, dict):
                with lock:
                    records.append(dict(time=time.time(), event=event))

        client.on_connect = on_connect
        client.on_subscribe = on_subscribe
        client.on_message = on_message
        client.connect_timeout = args.timeout
        pcap = output / "capture.pcapng"
        capture = subprocess.Popen([
            os.environ.get("DUMPCAP", "dumpcap"), "-i", args.capture_interface,
            "-f", f"udp dst port 9 and src host {args.pico_ip}",
            "-a", f"duration:{capture_seconds}", "-w", str(pcap),
        ], stdout=capture_log, stderr=capture_log)
        time.sleep(1)
        if capture.poll() is not None:
            raise RuntimeError("capture failed; see capture.log")
        client.connect(config["host"], config.get("port", 8883), keepalive=30)
        client.loop_start()
        if not subscribed.wait(args.timeout):
            raise RuntimeError("no successful event SUBACK")
        ready_deadline = time.monotonic() + 30
        while time.monotonic() < ready_deadline:
            with lock:
                ready = any("event=MQTT_READY subscribed=1" in line for _, line in serial_lines)
            if ready:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("Pico MQTT readiness not observed on UART")
        for case in matrix:
            time.sleep(1)
            start = time.time()
            publication = client.publish(topic + "/commands", case["payload"], qos=1, retain=False)
            publication.wait_for_publish(timeout=args.timeout)
            if not publication.is_published():
                raise RuntimeError("command PUBACK missing; no retry")
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                with lock:
                    matching = [r["event"] for r in records if r["event"].get("command_id") == case["command_id"]]
                    logs = [line for timestamp, line in serial_lines if timestamp >= start]
                if matching or (not case["event_required"] and any("event=COMMAND_REJECTED" in line for line in logs)):
                    break
                time.sleep(0.1)
            time.sleep(1)
            with lock:
                matching = [r["event"] for r in records if r["event"].get("command_id") == case["command_id"]]
                logs = [line for timestamp, line in serial_lines if timestamp >= start]
            event_ok = bool(matching) and all(
                e.get("schema_version") == 1 and e.get("gateway_id") == config["gateway_id"]
                and e.get("status") == case["status"] and e.get("result_code") == case["code"]
                for e in matching)
            if not case["event_required"]:
                event_ok = not matching and any(case["code"] in line for line in logs)
            dispatched = any("event=COMMAND_DISPATCHED" in line for line in logs)
            uart_ok = dispatched if case["udp"] else not dispatched and any("event=COMMAND_REJECTED" in line for line in logs)
            results.append(dict(name=case["name"], start=start, end=time.time(),
                                event_ok=event_ok, uart_ok=uart_ok, expected_udp=case["udp"]))
            (output / "progress.json").write_text(json.dumps(results, indent=2))
        time.sleep(12)
    except Exception as error:
        run_error = True
        (output / "error.txt").write_text(type(error).__name__ + ": " + str(error))
    finally:
        if client is not None:
            cleanup(client.disconnect)
            cleanup(client.loop_stop)
        stop.set()
        if reader is not None and reader.ident is not None:
            cleanup(lambda: reader.join(timeout=2))
            if reader.is_alive():
                cleanup_errors.append("UARTThreadStillRunning")
        if fd is not None:
            if original is not None:
                cleanup(lambda: termios.tcsetattr(fd, termios.TCSANOW, original))
            cleanup(lambda: os.close(fd))
        if capture is not None and capture.poll() is None:
            try:
                capture.wait(timeout=max(1, capture_seconds + 5))
            except subprocess.TimeoutExpired:
                run_error = True
                capture.kill()
                capture.wait(timeout=5)
        if capture is not None and capture.returncode != 0:
            run_error = True
        if capture_log is not None:
            cleanup(capture_log.close)
        run_error = run_error or bool(cleanup_errors)
        (output / "events.json").write_text(json.dumps(records, indent=2))
    pcap_ok = False
    try:
        decoded = subprocess.check_output([
            os.environ.get("TSHARK", "tshark"), "-r", str(pcap),
            "-Y", f"udp.dstport == 9 && ip.src == {args.pico_ip}",
            "-T", "fields", "-E", "separator=,", "-e", "frame.time_epoch", "-e", "udp.payload",
        ], text=True, stderr=subprocess.DEVNULL)
        (output / "packets.csv").write_text(decoded)
        expected = b"\xff" * 6 + bytes.fromhex(config["target_mac"].replace(":", "").replace("-", "")) * 16
        packets = [(float(line.split(",")[0]), bytes.fromhex(line.split(",")[1].replace(":", "")))
                   for line in decoded.splitlines() if "," in line]
        for result in results:
            observed = [payload for timestamp, payload in packets if result["start"] <= timestamp <= result["end"]]
            result["pcap_ok"] = (bool(observed) and all(p == expected for p in observed)) if result["expected_udp"] else not observed
        pcap_ok = True
    except Exception:
        pass
    with lock:
        resets = [line for _, line in serial_lines if re.search(r"event=BOOT\b", line)]
    complete = len(results) == len(matrix)
    automated_ok = evidence_ok(results, len(matrix), run_error, resets, pcap_ok)
    summary = dict(cases=results, complete=complete, automated_ok=automated_ok,
                   run_error=run_error, cleanup_errors=cleanup_errors, reset_observed=bool(resets),
                   G3="REVIEW_REQUIRED" if automated_ok else "OPEN",
                   G4="REVIEW_REQUIRED", capture_decoded=pcap_ok,
                   notes=["G4 requires Ethernet observation, packet checks and manual evidence review.",
                          "Reconnect, UDP failure injection and heap comparison require separate evidence."])
    (output / "report.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({"output": str(output), "G3": summary["G3"], "G4": summary["G4"]}))
    return 0 if automated_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
