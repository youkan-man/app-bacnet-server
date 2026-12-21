# Remaining delivery gates

This is an engineering implementation roadmap, not an approved formal Baseline.
No independent approval or conformance sign-off is implied.

## Full standard support
Define the normative edition/addenda and PICS/BIBB targets, then implement and test
the missing service behaviors and standard object algorithms listed in COVERAGE.md.
Keep schemas, handlers and verified behavior separately reported.

## Transport integration
Add and test BACnet/SC certificate/trust/hub/failover management, IPv6 and native
MS/TP support. Validate BBMD/FDR, routers and segmentation across real topologies.

## Operator workflows
Complete alarm/event acknowledgement, Schedule/Calendar visual editing, persistent
TrendLog/ReadRange, file/backup/restore workflows and object lifecycle management.

## Production boundary
Add user authentication/roles and scoped operation approvals, tamper-resistant
long-term audit storage, package/image locks with security scanning, deployment
runbooks, hardware interoperability and the applicable conformance tests.

The current repositories deliberately provide no auto-merge, no privileged host
access and no automatic deployment into an existing building network.
