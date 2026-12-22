# Architecture and scope

The user authorized implementation in two previously empty repositories. This is
an engineering-tool implementation, not an assertion of conformance to every
optional BACnet standard feature or a BTL certification.

## Owners and dependency direction

- models.py owns configuration/request invariants and units, without network/DB I/O.
- store.py owns transactional profile revisions, single-process state ownership and
  a bounded audit/COV event history.
- extensions.py owns declarative proprietary identifiers and primitive datatype
  registration. It does not accept Python, JavaScript, expressions or filesystem paths.
- protocol.py owns BACpypes lifecycle, network policy, deadlines, write arming and
  managed COV subscriptions. BACpypes owns wire encoding, state machines and priorities.
- api.py validates browser requests and translates domain failures into HTTP results.
- static/ owns operator interaction and rendering; it does not infer BACnet success.
- cli.py/settings.py are the only process configuration/composition boundary.

Input -> schema validation -> network/write policy -> BACnet operation -> response
or explicit timeout/error -> bounded audit event. A timed-out write has an unknown
remote outcome; the application does not automatically repeat it. BACnet's own
standard APDU retransmission policy remains part of the stack.

Profiles are edited only while the runtime is stopped. SQLite compare-and-swap
prevents lost updates. Profile save and its audit event commit atomically. Runtime
values and priorities are volatile; profile export is not a device backup service.

## Repository split

The server repository owns the reusable Python package and shared browser
workbench. The client repository pins an immutable server/core commit and supplies
its own entry point, image and configuration. Each owns its own BACnet transport endpoint;
the client does not require the server's HTTP API and can communicate with third-party
BACnet devices. One pinned core avoids divergent codecs and security rules.

## Safety boundary

HTTP binds all IPv4 interfaces by default and accepts ordinary LAN Host names.
BACnet binding and remote target selection are independent. No account or user
permission check is added. Origin checks, bounded JSON, constant intent headers
and explicit write confirmation remain input/operation safeguards.

networking.py owns endpoint parsing, per-request DNS resolution, host-interface
observation and a persistent destination registry separate from device profiles.
The browser selects a destination locally; it does not globally reroute another
operator's request. Empty allowed_networks means no CIDR restriction.

Runtime owns serialized network reconfiguration under its lifecycle lock. New
requests are rejected during replacement, in-flight operations are drained without
replay, the candidate transport is opened before profile commit, and failure
restores the old configuration/runtime where possible. COV and volatile objects
are explicitly released. Web settings and the listener remain unchanged.

## Verification

Pure model and storage tests, real BACnet/UDP loopback tests, API negative tests,
browser interactions and screenshots, and Docker build/start checks are separate
evidence classes. No transport failure is replaced with synthetic successful data.
Hardware interoperability, BTL testing and unimplemented transports remain separate
gates. The capability registry distinguishes schemas from incoming handlers and
tested behavior.

## Process limitations

The fetched Roadmap workflow requires an approved Baseline and an independent plan
review. Neither existed in these empty repositories. No such approval, Logical ID
or independent review is invented. Delivery remains a reviewable engineering branch;
the workflow's formal completion gate is not asserted.

## 0.2 ownership additions

The runtime owns one shared expiring write-confirmation state. No principal,
account, permission policy, session or identity middleware exists. New audit entries
do not claim a user identity. AuditChain owns key/checkpoint semantics and is updated
inside the Store transaction; snapshots never replace the existing audit chain.

Operational models own typed schedules/calendars/files/trends/alarms. Managed object
adapters provide persistence and bind upstream behavioral interpreters. Operations
owns typed remote workflows and reports actual protocol replies. ObjectServices and
EventServices add explicit bounded incoming handlers; they do not infer behavior
from the mere existence of a schema. Network-created simple objects are volatile.

SecureConnect owns operator-controlled credential files and atomic generations,
not a CA or hub service. IPv6 owns direct socket binding and explicit VMAC resolution;
BVLL/APDU encoding remains upstream. Browser operational pages never manufacture
successful values. Snapshots validate all data before a single stopped-runtime
transaction and use optimistic revision checking.

## MS/TP boundary

`mstp_models.py` owns serial-setting validation. `mstp.py` owns the bounded
subprocess protocol, readiness, pending SEND acceptance, receive queue and cleanup.
`native/mstp_bridge.c` owns TTY validation/exclusive lock and invokes the pinned
upstream token/CRC/RS-485 state machine. No CLI path is accepted in a profile.
Readiness means the serial port opened successfully, not that any remote device
has acknowledged a request. RX dispatch is separate from IPC reads to prevent a
reply waiting for an ACK from deadlocking the reader. Native failure makes /ready
return 503; it never silently falls back to an IP transport.

## Server hosting and UI revision

The server has a dedicated hosted-device manager and separate per-device runtime,
store and certificate context. The client has one shared destination selector,
not per-page endpoint inputs. Confirmation/unload dialogs are removed. See
[HOSTED-DEVICES.md](HOSTED-DEVICES.md) for the implemented boundary and lifecycle.
Tests in test_hosting.py and browser_hosting.py exercise actual independent BACnet
Device IDs and direct server/client workflows without mocked responses.
