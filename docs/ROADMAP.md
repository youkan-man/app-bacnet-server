# Remaining delivery gates after 0.2.1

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

## Still open
1. Native serial MS/TP, IPv6 BBMD/FDR, legacy data links, complete router management,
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
Draft PR state remains appropriate while the original all-standard scope is open.
No production deployment, infrastructure repair or automatic merge is performed.
