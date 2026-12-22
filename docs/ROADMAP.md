# Remaining delivery gates after 0.3

## Addressed in this change
Shared time-limited write confirmation, SC node/certificate/failover
integration, IPv6 normal-node integration, Schedule/Calendar workflows, alarms and
acknowledgement, persistent File/TrendLog, typed ReadRange/file clients, Workbench
snapshots, HMAC audit verification, bounded object/list lifecycle services, BBMD/FDR
and segmentation tests, actual COV renewal/cancellation, and dedicated GUI pages.

## Removed by request
Login, accounts, sessions, role policy, account CLI and authentication Compose
overlays have been removed. They are not deferred work and must not be reintroduced
as an implicit prerequisite for other features.

## Native MS/TP implementation delivered
The Linux native link, process lifecycle, configuration/GUI, Docker helper and
byte-level PTY interoperability tests are implemented. Real RS-485 hardware and
long-duration qualification remain open rather than being inferred from PTY success.

## Still open
1. Physical MS/TP hardware qualification, IPv6 BBMD/FDR, legacy data links, complete router management,
   and real-network qualification for multicast/failover/segmentation edge cases.
2. All standard optional domain object algorithms and service semantics, including
   full Life Safety, Access Control, Elevator and every alarm/enrollment algorithm.
3. Standard Device Backup/Restore state-machine behavior, all SC Network Port and
   certificate File commands, record-oriented local File objects, arbitrary schedule
   data types/calendar patterns in visual editors, and full live-state persistence.
4. Production CA/CRL integration, external audit-checkpoint storage, independent
   security assessment, long-duration load/renewal testing and hardware acceptance.
5. Licensed normative edition/addenda baseline, explicit device-profile/BIBB targets,
   accurate PICS, applicable 135.1 conformance testing and any required BTL certification.

This repository has no approved formal Baseline or independent review sign-off.
Tested, bounded changes are merged after CI; the overall standard scope does not
block delivery of verified work. No production deployment or unrelated infrastructure
repair is performed.

## Dynamic connections
Web exposure is no longer tied to loopback or the BACnet bind. Named target
CRUD, current host interfaces, per-request DNS and serialized BACnet-only rebind
with restoration on failure are implemented. No login/permissions were added.
This does not configure host NICs/VLANs/VPN routes or claim simultaneous multi-port
BACnet routing. Those require distinct design and qualification.
