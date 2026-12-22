# Validation and evidence

Run pytest for schema, storage, HTTP boundary, real BACnet/UDP and extension tests.
Protocol tests bind two independent loopback UDP endpoints and exchange actual
BACnet APDUs. They do not mock request results. Each fixture closes sockets and tasks.

The vendor test first performs Who-Is/I-Am, records the learned Vendor ID in the
stack device-information cache, and then reads/writes a proprietary object/property.
This guards against confusing a local schema definition with remote device identity.

The browser script starts separate server/client HTTP+BACnet processes, uses
Chromium, performs discovery, remote browsing, read, explicit write confirmation,
COV monitoring/cancellation, generic service read and draft preservation. It captures
1440x960 desktop and 390x844 mobile screenshots and checks page-level overflow.

Screenshots are artifacts for visual review, not proof that all accessibility or
usability requirements are met. Evaluate long labels, keyboard behavior, real-device
latency, large lists and browser combinations before production acceptance.

The Docker check starts a non-root, read-only-rootfs container with dedicated writable
state. The client repository additionally runs independent containers exchanging UDP
discovery and ReadProperty requests. No test requires a production building network.

CI artifacts include pytest JUnit output, browser summary/screenshots when reached,
container logs/readiness when reached, dependency inventory and exact tested source.
Artifacts from a failed run may contain only the steps reached before failure.
Use the workflow conclusion and the specific step conclusions; artifact existence
does not mean success.

Not tested by this suite: third-party hardware, serial links, independently
implemented BACnet/SC peers, routed multi-subnet field deployments, multi-day COV
soak, power-loss recovery, full protocol conformance, long-term load and
physical-process safety. Account/session/role behavior is tested in the additional
suites below; this is not an external security audit.

## 0.2 additional suites

- test_auth: password hashes, rate limits, roles, sessions, session-scoped write arms.
- test_audit/test_snapshots: tamper/retention/restart, snapshot validation and atomic rollback.
- test_operational: actual Schedule/Calendar, alarm acknowledgement, AtomicFile and persistent ReadRange.
- test_secure_connect: real TLS 1.3/WebSocket hubs, trust failures and primary-to-failover communication.
- test_ipv6: real IPv6 UDP and explicit BVLL VMAC resolution; no IPv6 socket mocks.
- test_object_services: real Create/Delete/List operations and protected-object rejection.
- test_transport_regressions: loopback BBMD/FDR, segmented response, actual COV refresh beyond its original lease.
- scripts/browser_operations.py: actual authenticated browser operations against live BACnet objects, including snapshot restore.

A local container's managed browser denied localhost navigation with ERR_BLOCKED_BY_ADMINISTRATOR.
That browser policy was not modified or bypassed. Browser evidence is produced by the
existing authorized GitHub Actions Chromium job instead. Local protocol/API tests and
CI/browser tests are separate evidence categories.

## Snapshot byte preservation

Snapshot export/import transports the original JSON text without browser number
reserialization. This preserves the checksum and values such as 21.0, -0.0,
exponent notation, and integer counters outside JavaScript's exact-number range.
Metadata is parsed only for display. The actual restoration still checks the
server-side SHA-256, schema, size limits, stopped runtime and expected revision.

The JavaScript regression checks the opaque request builder. The HTTP regression
runs that same JavaScript builder against an exported snapshot, then restores it
through the real endpoint. The browser test additionally compares downloaded bytes
with the export response and verifies that restoration returns HTTP 200.
