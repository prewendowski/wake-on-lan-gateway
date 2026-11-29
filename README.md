# Wake-on-LAN Gateway

[![Build and checks](https://github.com/prewendowski/wake-on-lan-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/prewendowski/wake-on-lan-gateway/actions/workflows/ci.yml)

Wake a wired computer remotely through MQTT using a Raspberry Pi Pico 2 W.

## Overview

This gateway bridges MQTT requests to Wake-on-LAN broadcasts, allowing a client
to wake a computer without being on the same local network. The firmware uses
C++23, the Raspberry Pi Pico SDK, lwIP and mbedTLS; a Python client sends
requests and reports their results.

An MQTT client publishes a wake command to a broker over TLS. The Pico connects
to the same broker over TLS, checks the command against its configured gateway
and single target, and sends a 102-byte Wake-on-LAN magic packet as a UDP
broadcast on port 9. The target must be reachable by broadcast from the Pico's
Wi-Fi network. A packet-sent event reports that the network stack accepted the
send; it does not confirm that the computer received the packet or woke up.

## Features

- Receives wake requests over an authenticated, TLS-protected MQTT connection.
- Checks each request against the configured gateway and target identifiers.
- Sends a Wake-on-LAN magic packet as a UDP broadcast.
- Attempts to publish a result event for each valid, identifiable request.
- Supports up to three configured Wi-Fi networks and synchronizes time for TLS.
- Provides a command-line client with a dry-run option.

## Getting started

## Prerequisites

- Raspberry Pi Pico 2 W and a computer connected by Ethernet, with Wake-on-LAN
  supported and enabled in its firmware and operating system.
- A Wi-Fi network accessible to the Pico. The firmware connects using WPA2 AES
  authentication.
- An MQTT broker reachable by the Pico and client, offering TLS 1.2, a server
  certificate, and username/password authentication. Obtain the PEM CA
  certificate that verifies the broker's certificate.
- DNS and NTP access from the Pico, plus network access to the broker. NTP
  normally uses UDP port 123; the default server is `pool.ntp.org` and a local
  server can be configured instead.
- CMake 3.16 or newer, Python 3.9 or newer, Ninja or Make, and an ARM embedded toolchain
  with C++23 support (`arm-none-eabi-gcc` and `arm-none-eabi-g++`).
- Raspberry Pi Pico SDK 2.3.1 or newer, including its initialized submodules.
  Set `PICO_SDK_PATH` to the SDK checkout.

The Python MQTT client has an additional dependency, installed below. The
firmware build uses the SDK's lwIP and mbedTLS components.

## Configure the firmware

Clone the repository and copy the example configuration:

```sh
git clone https://github.com/prewendowski/wake-on-lan-gateway.git
cd wake-on-lan-gateway
cp config.example.ini config.conf
```

Edit `config.conf` as an INI file. Replace the example values, including the
empty broker password: enabled MQTT requires both a nonempty username and
password. The configuration generator accepts these fields:

| Section | Field | Meaning and requirements |
| --- | --- | --- |
| `project` | `gateway_id` | Required gateway identifier and MQTT client ID. |
| `target` | `target_id` | Required identifier for the one allowed target. |
| `target` | `wired_mac` | Required target Ethernet MAC: six hexadecimal byte pairs separated by `:` or `-`. |
| `broker` | `broker_host` | Broker address or name; defaults to the nonfunctional example host. |
| `broker` | `broker_port` | TCP port, 1-65535; defaults to `8883`. |
| `broker` | `username`, `password` | MQTT credentials; both must be nonempty when MQTT is enabled. |
| `broker` | `tls_server_name` | Name checked against the broker certificate and sent as TLS server name; defaults to `broker_host`. |
| `broker` | `ntp_server` | NTP server name or address; defaults to `pool.ntp.org`. |
| `broker` | `mqtt_enabled` | Boolean, defaults to `true`. When false, the gateway cannot receive wake commands. |
| `wifi.1` through `wifi.3` | `ssid`, `password` | One to three networks, numbered consecutively from `wifi.1`. Both keys are required; the SSID must be 1-32 UTF-8 bytes, and the WPA2 passphrase 8-63 UTF-8 bytes. |

Gateway and target IDs must contain 1-64 printable ASCII characters, excluding
`/`, `+` and `#`. Server names must be nonempty printable ASCII without spaces.
The generator validates these values during CMake configuration.

### TLS and time

Place the PEM CA certificate used to verify the broker at `secrets/ca.crt`:

```sh
mkdir -p secrets
cp /path/to/broker-ca.crt secrets/ca.crt
```

The firmware verifies the broker certificate and its name against
`tls_server_name`. That name must match the certificate even if `broker_host`
is a different address. Before connecting to MQTT, the Pico obtains the current
time using SNTP so it can check certificate validity dates. It must be able to
resolve and reach the configured NTP server as well as the broker. A CA file is
required at CMake configuration time even if MQTT is disabled.
SNTP is not authenticated: use a time source and network appropriate to your
trust environment. Initial MQTT connection waits for time synchronization. After
Wi-Fi loss, the firmware continues advancing its last synchronized time until
SNTP updates it again.

## Build and flash

For example, using Ninja:

```sh
export PICO_SDK_PATH=/path/to/pico-sdk
cmake -S . -B build -G Ninja
cmake --build build
```

CMake reads `config.conf` and `secrets/ca.crt` by default. To use other files,
set the cache variables when configuring:

```sh
cmake -S . -B build -G Ninja \
  -DFIRMWARE_CONFIG_FILE=/absolute/path/to/config.conf \
  -DFIRMWARE_CA_FILE=/absolute/path/to/ca.crt
cmake --build build
```

Hold BOOTSEL while connecting the Pico by USB, then copy `build/firmware.uf2` to
the USB mass-storage device that appears. The Pico reboots into the firmware.

Configuration and credentials are compiled into the firmware and the generated
build files. Treat both the build directory and firmware images as sensitive.
Rebuild and reflash after changing configuration or the CA certificate; CMake
tracks those inputs and regenerates its headers. Do not edit the generated
headers directly. The default private configuration, secrets directory and
build directory are excluded from Git, but custom paths need appropriate care.

## Send a wake request

Create a Python environment and install the client dependency:

```sh
python3 -m venv build/client-venv
. build/client-venv/bin/activate
python -m pip install -r scripts/requirements.txt
```

Copy `scripts/client.example.json` to a private location, for example
`secrets/client.json`, and edit it. Set `host`, `port`, `ca_file`, `username`,
`password`, and a distinct `client_id` for the client. Set `gateway_id` and
`target_id` to match the firmware configuration. The client verifies the broker
certificate against `host`; use a host name covered by that certificate. The
example's `target_mac` is not used by the command client: the target MAC is
configured in the firmware.

Inspect a request without connecting, then send one:

```sh
python scripts/command_client.py --config secrets/client.json --dry-run
python scripts/command_client.py --config secrets/client.json
```

The client publishes a non-retained QoS 1 `network.wake` command to
`ddcp/v1/gateways/<gateway_id>/commands` and listens for its corresponding
event on `ddcp/v1/gateways/<gateway_id>/events`. Grant the gateway permission
to subscribe to commands and publish events, and the client permission to
publish commands and subscribe to events. Use broker access controls to limit
who can issue wake commands.

Commands are not exactly-once: MQTT QoS 1 can redeliver a request, and the
gateway does not deduplicate command IDs. Never publish commands as retained
messages; clear any stale retained command before bringing the gateway online,
as it can be delivered again on subscription.

The client prints the matching event with `MAGIC_PACKET_SENT`, `FAILED`, or
`REJECTED` status. `MAGIC_PACKET_SENT` means the UDP send was accepted;
`FAILED` indicates a send failure, and `REJECTED` indicates an invalid or
unauthorized command. If no matching event arrives before the timeout, the
client prints `UNKNOWN`; this does not establish whether a packet was sent.
Some malformed requests cannot produce an event if their identifying fields
cannot be recovered.
The gateway attempts to publish the event, but an MQTT failure can prevent its
delivery even after the UDP send is accepted. CLI exit codes: `0` = packet send
accepted, `2` = no result received, `3` = packet send failed, `4` = request
rejected. Argument and configuration errors can also return a nonzero code.

### Reconnection

The gateway tries configured Wi-Fi networks in order until one acquires an IP
address. A connected network without a route to the broker does not trigger
Wi-Fi slot failover. After Wi-Fi loss, it retries the configured networks;
after an unsuccessful MQTT connection callback it waits three minutes before
retrying. Check the serial logs for Wi-Fi, DNS, time, TLS, and MQTT events.

## Verification

Run the offline checks from the repository root with Python 3.9+ and a host
`g++` supporting C++23 and address/undefined-behavior sanitizers:

```sh
python3 -B tests/test_firmware_offline.py
python3 -B tests/test_client_offline.py
python3 -B tests/test_generate_config.py
```

These exercise portable logic, mocked client behavior, and configuration
generation; they do not test a real network or board. CI also cross-builds the
firmware with sample inputs. Neither a host test nor a cross-build proves
hardware behavior.

For board-level investigation, `tests/verify_hardware.py --help` describes the
serial device, Pico IP, capture interface, output directory, and client
configuration arguments. It requires the client dependency, access to UART,
`dumpcap` and `tshark`, and permission to capture traffic. The capture point must
see the Pico's UDP traffic. Its `REVIEW_REQUIRED` result calls for manual
evidence review; capture alone does not prove target receipt or wake. See
`tests/capture-tools.env.example` for capture executable overrides. Run it only
on a network and target you are authorized to test.

## Project structure

- `src/` - entry point and TLS time support.
- `include/` - network, MQTT, TLS configuration and firmware integration.
  - `include/ddcp/portable/` groups platform-independent command and Wake-on-LAN
    logic separately from Pico-specific networking code.
- `cmake/` - templates for generated configuration and CA headers.
- `scripts/` - configuration generator, MQTT command client and standalone
  Wake-on-LAN sender.
- `tests/` - host tests and hardware verification tools.

## License

This project is licensed under the MIT License.
