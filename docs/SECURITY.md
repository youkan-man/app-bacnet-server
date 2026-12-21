# Security boundary — 0.2

Loopback deployments may run in explicit local-admin mode. A non-loopback HTTP bind
fails closed unless an operator account file and Secure Cookie mode are configured.
Use HTTPS termination, explicit WORKBENCH_ALLOWED_HOSTS / WORKBENCH_ALLOWED_ORIGINS,
firewall rules and protected credential mounts. uvicorn does not trust forwarded
headers. At an HTTPS reverse proxy, explicitly allow the public HTTPS origin.

Accounts use salted scrypt hashes (N=16384,r=8,p=1), supplied through an operator-owned
file. No default password exists. Passwords are entered with getpass, not CLI arguments.
Login has per-peer/global bounds and bounded concurrent password work. Sessions are
random identifiers stored hashed in memory, absolute-lifetime bounded, HttpOnly and
SameSite=Strict. Restart or logout revokes them. Account changes require a restart.
Viewer/operator/admin authorization applies server-side, including direct HTTP calls.
Write-arm authorization is scoped to the current session and expires independently.

Host/Origin/custom-header/JSON/body-size/CSP controls remain defense in depth, not
replacements for login. Static assets and /health contain no device configuration;
other data APIs require a session when authentication is enabled. Existing local
mode remains intentionally available only for trusted loopback operation.

Outbound API BACnet targets are explicit literal addresses/VMACs with CIDR controls
where IP endpoints exist. BBMD and SC hub destinations are validated too. The policy
is not an OS firewall; protect inbound BACnet and automatic responses separately.
Standard BACnet/IP, including IPv6, is not encrypted. Only the integrated SC path
uses mutual TLS. No automatic insecure fallback or secret export is implemented.

Network mutations default to denied. Per-operation write confirmation does not
replace remote access controls or physical-process safety. Confirmed write timeouts
can have unknown remote outcomes; do not automatically replay them. WPM may partially
apply before a remote error. Subscriptions use real lease renewal and wire cancellation;
an interrupted cancellation is not reported as a confirmed remote cancellation.

Vendor/operational definitions are validated data, not executable Python/JavaScript.
Object counts, arrays, requests, file sizes, trend records, sessions and operations
are bounded. Runtime Create/Delete protects configured objects from accidental
network deletion. Import data is not allowed to choose arbitrary filesystem paths.

SQLite has single-process state ownership and transactional configuration/audit.
HMAC-linked events detect database-only alteration when the separate audit key is
protected. This is not immunity from a host administrator, theft of both DB and key,
or rollback of a matched pair. Export signed checkpoints to independent storage.
History retention is bounded; no indefinite audit-retention guarantee is made.

Snapshots exclude accounts, session data, private certificate keys and audit keys.
Protect their operational names/values nonetheless. Credential backups, key access,
external checkpoint retention, CA/CRL operations and incident response are operator
responsibilities. Never connect development code to safety-critical equipment without
an isolated test network, review and appropriate physical safeguards.
