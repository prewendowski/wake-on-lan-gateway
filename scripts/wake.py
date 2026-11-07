#!/usr/bin/env python3
import argparse
import socket
import sys

BROADCAST_PORT = 9
BROADCAST_ADDRESS = "255.255.255.255"


def parse_mac(value):
    parts = value.replace("-", ":").split(":")
    if len(parts) != 6 or any(len(part) != 2 for part in parts):
        raise ValueError(f"invalid MAC address: {value}")
    try:
        return bytes(int(part, 16) for part in parts)
    except ValueError as error:
        raise ValueError(f"invalid MAC address: {value}") from error


def build_packet(mac):
    return b"\xff" * 6 + mac * 16


def main():
    parser = argparse.ArgumentParser(description="Send a Wake-on-LAN magic packet")
    parser.add_argument("mac", help="target MAC address, e.g. D8-5E-D3-0D-0E-A2")
    parser.add_argument("--address", default=BROADCAST_ADDRESS)
    parser.add_argument("--port", type=int, default=BROADCAST_PORT)
    args = parser.parse_args()

    try:
        mac = parse_mac(args.mac)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1

    packet = build_packet(mac)
    if len(packet) != 102:
        print(f"unexpected packet size: {len(packet)}", file=sys.stderr)
        return 1

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (args.address, args.port))

    print(f"magic packet sent ({len(packet)} bytes) to {args.address}:{args.port}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
