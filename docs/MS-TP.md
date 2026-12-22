# Native MS/TP — configuration and evidence

The Linux image contains `bacnet-mstp-bridge`, built from the exact bacnet-stack
commit in `native/upstream.lock.json`. It is a serial MS/TP link, not a BACnet/IP
router or synthetic device. BACpypes owns the application/network layers; the
native process owns CRC, token management, framing and the Linux RS-485 port.

## Start with an explicitly mapped device

```sh
export BACNET_MSTP_DEVICE=/dev/ttyUSB0
export BACNET_MSTP_GID=$(stat -c %g "$BACNET_MSTP_DEVICE")
docker compose -f compose.yaml -f compose.mstp.yaml up --build -d
```

Use the same overlay in the client repository (its service is named `client`).
Only the selected device is mapped, at `/dev/bacnet-mstp`; its numeric host group
is added to the non-root process. Do not use privileged mode, a Docker socket,
or a broad `/dev` bind. Two processes must not share the same serial device.

The existing browser profile editor includes an MS/TP form. Stop communication,
set the form, apply it to the JSON draft, save, and restart. Example network:

```json
{
  "transport": "mstp",
  "address": "1",
  "mode": "normal",
  "allow_broadcast": true,
  "timeout_seconds": 8,
  "mstp": {
    "device": "/dev/bacnet-mstp",
    "baud": 38400,
    "max_master": 127,
    "max_info_frames": 1
  }
}
```

`address` is the local master MAC, decimal 0..127 and not above `max_master`.
Remote addresses are decimal 0..254. Use `*` for broadcast only after enabling it.
The IP CIDR fields are not used for a serial link. IP/SC/BBMD transport parameters
cannot be combined with MS/TP. Supported fixed rates are 9600, 19200, 38400,
57600, 76800 and 115200 bps; both sides must use the same physical bus speed.

The helper path is a process setting (`WORKBENCH_MSTP_HELPER`), never a profile
field or user-uploaded command. A missing helper, invalid/non-TTY device, duplicate
owner or startup failure is an error, not a reason to fall back to IP.

## Operational status

`GET /api/mstp/statistics` obtains native counters. The GUI exposes this action in
the serial form. Readiness means the serial port and IPC connection are open;
it does not assert an active peer, healthy electrical wiring or a remote ACK.
A dead helper or lost TTY makes `/ready` return 503 and disables operation buttons.
Stop closes and reaps the process, restores TTY settings and releases the exclusive
port lock. Runtime restart is explicit, not a repeated hidden write attempt.

The native SEND response acknowledges queue acceptance, not device success. Actual
confirmed BACnet services must still produce their normal ACK/error/reject/abort.
The application maximum APDU is 480 bytes; segmented replies stay within the
classic 501-byte NPDU limit. Runtime port metadata cannot acknowledge changes to
baud/MAC/Max_Master that have not actually been applied to hardware: edit the
stopped profile instead. BACpypes' current property name is `max-manager` (ID 64).

## Build and tests

```sh
sh native/build.sh "$PWD/native-installed"
export WORKBENCH_TEST_MSTP_HELPER="$PWD/native-installed/bin/bacnet-mstp-bridge"
export WORKBENCH_REQUIRE_MSTP_TESTS=1
python -m pytest tests/test_mstp.py -q
python scripts/browser_mstp.py
```

An existing exact checkout can be passed as `BACNET_STACK_SOURCE` for offline
builds. The default build fetches and verifies the pinned commit. Images retain
corresponding upstream source and original notices under
`/usr/local/share/bacnet-mstp/`, plus the Workbench bridge/build sources.

Tests use two Linux pseudo-terminal devices and a byte-only wire. Both peers run
the real native token/CRC state machine. Tests check token/Poll-For-Master/data
frames and CRC residues, actual Who-Is/I-Am, Network Port properties, priority
write/relinquish, COV notification/cancellation and segmented 206-object responses.
Negative tests cover malformed IPC, invalid CRC, duplicate TTY ownership, process
failure, TTY hangup, cleanup, invalid profiles and accidental non-TTY paths.
Browser tests exercise actual serial discovery/read/write, counters, setting save
and restart, and disconnected states at desktop/mobile widths without login.

Native tests are explicitly skipped when the helper is absent during a Python-only
local test run. CI builds it first and sets `WORKBENCH_REQUIRE_MSTP_TESTS=1`, so a
missing native artifact fails CI instead of silently reducing coverage.

## Scope still requiring field verification

No electrical RS-485 device is attached to CI. PTYs do not qualify transceiver
turnaround, half-duplex direction control, termination, biasing, cable length,
USB latency, baud accuracy, collisions or third-party hardware. Use a supported
automatic-direction adapter; configure any kernel/adapter direction mode outside
this application. Auto-baud/zero-configuration, slave/proxy modes, extended frames,
native routing between multiple physical networks and BTL certification are not
claimed. Validate on an isolated test bus before connecting operational equipment.

## IPC and upstream boundary

Protocol v1 is bounded binary `[kind:u8][length:u16 big-endian][payload]`.
READY carries version and MTU; SEND includes request ID, destination and NPDU;
queue ACK includes ID/accepted; RX includes both source and destination (broadcast
metadata is preserved); STATS includes nine uint32 counters. stdout is protocol
only and stderr is drained with bounded retention.

The GNU linker receive-delivery hook preserves the destination omitted by the
stock `dlmstp_receive` interface. It copies accepted PDUs into a bounded queue; it
does not change the upstream token/CRC algorithms. Pipe I/O stays on the helper's
main thread, not the timing-sensitive state-machine thread. Python separates IPC
reads from NPDU handling so a generated reply cannot deadlock waiting for its own
queue ACK.

Primary implementation references are the pinned upstream
`ports/linux/dlmstp.c`, `ports/linux/rs485.c`, `src/bacnet/datalink/mstp.c`, and
BACpypes3 `app.py`, `comm.py`, `netservice.py`, `local/networkport.py`.
