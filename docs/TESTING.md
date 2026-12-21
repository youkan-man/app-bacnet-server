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

Not tested by this suite: real hardware, serial links, BACnet/SC trust or failover,
BBMD across subnets, multi-day COV renewal, power-loss recovery, full protocol
conformance, long-term load, multi-user authorization and physical-process safety.
