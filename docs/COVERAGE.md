# BACnet support and evidence matrix

## Interpretation

The intended standards baseline is ANSI/ASHRAE 135-2024, with additions considered
explicitly during later conformance work. The application does NOT assert complete
support for that standard, every historical service, every BIBB, every object algorithm,
every transport, or BTL certification. The stack's Device object reports its own
protocol revision; that number alone is not a conformance result.

The live /api/catalog derives service codecs, incoming handler presence and object
schemas from the installed BACpypes3 version. It distinguishes:
- a schema/encoder exists;
- an incoming handler exists;
- local object behavior exists rather than just a property schema;
- the operation is covered by an executable interoperability test.

An unsupported operation returns an error/reject; it is never replaced by a successful mock.

## Delivered and tested paths

|Area|Client|Server|Evidence|
|---|---|---|---|
|BACnet/IP IPv4|Own UDP socket|Own UDP socket|Real UDP loopback; independent Docker peers|
|Who-Is / I-Am|Discovery with address/device filters and cache|Responder|test_wire.py|
|ReadProperty|Typed read, array index|Library handler|test_wire.py|
|ReadPropertyMultiple|Batch read|Library handler|test_wire.py|
|WriteProperty|Explicit arming, confirmation, typed conversion|Inbound policy + library handler|test_wire.py|
|WritePropertyMultiple|Proper per-service context-tag encoding|Library handler|test_wire.py|
|Command prioritization|1–16 except reserved 6, Null relinquish|Priority array and relinquish-default|test_wire.py|
|SubscribeCOV|Managed subscription/renewal/cancellation|Library COV object behavior|Notification and cancellation tested; long-running renewal soak pending|
|Analog/Binary/Multi-state|Read/write as permitted by the object|Configured test points; commandable outputs/values|test_wire.py|
|Proprietary objects/properties|Schema loaded and Vendor ID learned via I-Am|Declarative numeric IDs and primitive types|test_extensions.py|
|Configuration/audit|Import/export, CAS, bounded history|Same core|test_models.py, test_store.py, test_api.py|
|Browser GUI|Discovery/read/write/COV/service console|Object inspector/profile|scripts/browser_check.py|

## Library-backed, not end-to-end qualified

Who-Has/I-Have; segmentation across large transfers; routed networks; Foreign Device
registration and BBMD distribution; ReadRange/TrendLog; files; schedules/calendars;
alarm/event algorithms; device management; object creation/deletion; list operations;
private transfer and miscellaneous service codecs.

The generic service console exposes installed request codecs, NOT a promise that
each service is supported by this server or the selected remote device. A caller
must supply the appropriate JSON schema. Server behavior is controlled by actual
handlers and configured object algorithms, not by the availability of the encoder.

Specific gaps include a complete alarm acknowledgement workflow, complete Schedule
and Calendar authoring/validation, file content lifecycle, persistent trend-log
management, all standard object's intrinsic-reporting algorithms, and a documented
PICS/BIBB profile verified against the official test specification.

## Not integrated in this release

BACnet/SC certificate enrollment, trust management and hub/failover GUI; IPv6 BACnet/IP;
native MS/TP serial framing and token management; Ethernet, ARCNET, LonTalk and PTP
data links; full network-router management; full backup/restore semantics; complete
audit/authentication service behavior; Life Safety, Access Control, Elevator and
all other optional domain-specific object state machines.

BACpypes3 may provide pieces of these capabilities. "Not integrated" describes this
application, not a blanket statement about the upstream library.

## Acceptance still required for a full-standard product

Select the target device profiles and supported BIBBs, establish a licensed normative
standard/addenda baseline, complete the missing implementations, publish an accurate
PICS, test third-party devices and real network topologies, run the applicable 135.1
conformance tests, and complete any desired BTL certification separately.

No generated feature-count percentage is used to imply that the above work is done.
