# BACnet coverage and acceptance evidence — 0.3.1

The intended baseline remains ANSI/ASHRAE 135-2024. This is **not** a full-standard,
all-BIBB or BTL-certified implementation. Service schema availability, an incoming
handler, a configured object algorithm and an executed interoperability test are
separate properties. /api/catalog reports installed codecs and real handlers.

|Capability|Application status|Executed test boundary|
|---|---|---|
|IPv4 BACnet/IP, Who-Is/I-Am, RP/RPM/WP/WPM|Implemented|Actual UDP peers and independent Docker containers|
|Priorities and Null relinquishing|Implemented; priority 6 reserved|Real APDU round trip|
|COV subscribe/renew/cancel|Implemented; cancellation now exits the context normally|Notification after original 30-second lifetime; renewal and wire cancellation observed|
|Segmented object-list transfer|Implemented through stack|256-object response exceeding a single APDU|
|BBMD / Foreign Device|Implemented through stack|Actual loopback FDR registration and forwarded discovery; multi-subnet hardware not qualified|
|Native MS/TP|Linux isolated bacnet-stack process; serial settings, counters and Docker device mapping|Actual token/CRC/framed discovery, read/write/COV and segmented replies over OS PTYs; no hardware claim|
|IPv6 normal node|Integrated|Real IPv6 UDP VMAC resolution, discovery, read/write; link-local multicast LAN qualification pending|
|BACnet/SC node|Integrated|TLS 1.3 mutual trust, read/write, primary-hub failure and failover; wrong CA/expired credentials rejected|
|SC certificate lifecycle|CSR, key-match/validity/trust validation, atomic generation activation|Generated test-only PKI and negative tests; external CA enrollment/CRL distribution remain operator workflows|
|Schedule / Calendar|Configured interpreters, concrete-date/weekly/exception editor, typed remote read/write|Actual objects, evaluation boundaries and remote WPM/RPM|
|File|Persistent bounded stream server; stream and record client read; stream write|Real AtomicReadFile/AtomicWriteFile and restart persistence|
|TrendLog / ReadRange|Persistent records/counters; position/sequence/time client API|Actual records, range read, restart and snapshot restore|
|Alarms/events|Out-of-Range analog value behavior; event/alarm summaries; timestamp-specific acknowledgement; notification receive|High-limit transition, acknowledgement and stale timestamp rejection|
|Create/DeleteObject|Bounded AV/BV/MSV creation; delete runtime-created objects only|Real service round trip and protected Device rejection|
|Add/RemoveListElement|List-valued properties, bounded replacement|Calendar date-list add/remove over UDP|
|Vendor extensions|Declarative proprietary object/property IDs and primitive types|Discovery-learned vendor ID and typed read/write|
|Console access|No login or user permissions; all callers have the same operations|Account-free API access, removed endpoints/assets, two-browser shared write state|
|Audit and snapshots|HMAC chain/checkpoint; transactional Workbench snapshot restore|DB modification/tail/checkpoint detection, retention, restart, invalid restore rollback|
|Dynamic network selection|LAN HTTP independent of local BACnet interfaces; named destinations, per-request DNS, rollback on failed rebind|Real UDP peers and LAN HTTP/browser tests; OS/VPN routing must already exist|
|GUI and Docker|Japanese desktop/mobile; direct access and dedicated operator pages|Browser flows/screenshots and non-root/read-only container checks|

## Deliberate limits

- Native MS/TP serial/token integration is implemented for Linux normal master nodes.
  RS-485 electrical/driver qualification, auto-baud, slave/proxy and extended frames
  remain unqualified or outside this implementation. IPv6 BBMD/FDR is not integrated. Ethernet, ARCNET, LonTalk and PTP links are not integrated.
- The tool is an SC **node**, not a production hub/certificate-authority service.
  Direct SC connections, every Network Port command and standard certificate File
  enrollment workflows are not all integrated. Trusted operational certificates
  and issuer trust sets are supplied by the deployment owner.
- Hardware interoperability, real multi-subnet routing, IPv6 multicast across
  interfaces, long-duration soak, all segmentation failure/retry combinations and
  physical-process safety remain unverified.
- Schedule form editing supports real/unsigned/boolean/binary values, seven concrete
  daily programs and concrete-date exceptions. Wildcard calendar patterns and
  arbitrary remote/device property references remain accessible as raw schemas but
  are not silently converted by the form editor.
- File servers in this release are stream-oriented. Record-oriented remote reads
  are a client feature, not a claim that the local File server implements record mode.
- Alarm algorithms beyond the configured Out-of-Range family, full enrollment
  summary filtering, Life Safety, Access Control, Elevator, lighting/color/control
  and all optional domain-specific state machines remain incomplete.
- The generic service console can encode installed requests; a codec is **not**
  proof of incoming service implementation or complete interoperability.
- Workbench snapshots do not implement standard BACnet Device Backup/Restore,
  capture all volatile values/priority arrays, or export private certificate or audit keys.
- Audit-chain protection assumes the key is protected separately from database
  modification. Independently retained checkpoints are required for rollback detection.

No feature percentage, invented certification, independent review or formal
Baseline approval is used to convert these remaining gates into completed work.

## Server hosting and UI revision

The server has a dedicated hosted-device manager and separate per-device runtime,
store and certificate context. The client has one shared destination selector,
not per-page endpoint inputs. Confirmation/unload dialogs are removed. See
[HOSTED-DEVICES.md](HOSTED-DEVICES.md) for the implemented boundary and lifecycle.
Tests in test_hosting.py and browser_hosting.py exercise actual independent BACnet
Device IDs and direct server/client workflows without mocked responses.
