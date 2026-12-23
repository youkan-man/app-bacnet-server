# Deployment boundary — 0.2.1

The application has no login, account database, session cookies or role-based access
control. All API clients and browsers have the same operations. No local-admin
identity or hidden all-users-admin fallback is created. Reaching the HTTP console
allows configuration changes, certificate management and snapshot restoration.

Default HTTP binds 0.0.0.0 and BACnet uses a separate binding. A non-loopback HTTP
bind is allowed without an account file or Secure Cookie configuration. Use only a
trusted isolated LAN, firewall rules and protected credential mounts.
WORKBENCH_ALLOWED_HOSTS is optional (default *); explicit Origin configuration is
only needed when using a different public HTTPS origin behind a proxy. Do not expose this engineering
console directly to the Internet. uvicorn does not trust forwarded headers; when
using HTTPS termination, explicitly allow the public HTTPS origin.

Host/Origin/custom-header/JSON/body-size/CSP checks are retained for browser-origin
and input safety. They do not authenticate a user or grant different roles. Invalid
cross-origin requests can still return HTTP 403; malformed or unsafe operations
remain rejected. The custom request header is a constant, not a credential.

There is no application write-arming gate or expiry. The legacy write-arm API is
an inert compatibility operation: it cannot disable writes or start a timer.
Actual remote BACnet object/property/type/priority rules still apply. Writes are
explicit user actions; there is no automatic write retry after ambiguous results.

Outbound BACnet targets use IP/DNS names or VMACs. CIDRs are optional restrictions,
not an implicit loopback requirement; empty allowed_networks means unrestricted.
Broadcast is opt-in. BBMD and SC hub destinations are validated. These safeguards
are not an OS firewall: protect inbound BACnet and automatic responses separately.
Standard BACnet/IP, including IPv6, is not encrypted. BACnet/SC still uses mutual
TLS certificates because that is part of the wire protocol, not a console login.
No automatic plaintext fallback or private-key export is introduced.

The deprecated accept_network_writes profile field does not impose a global deny
gate. Configure actual device properties as required. A timed-out write may already have applied; do not automatically replay it. WPM may partially
apply before a remote error. COV lease renewal and wire cancellation remain real
protocol operations. Configuration schemas, bounded resource sizes and protection
for data integrity remain in place. Object editing does not require stopping the device.

SQLite has single-process state ownership and transactional configuration/audit.
New audit entries contain operations and outcomes without a synthetic user/role.
Existing signed history is left intact, including any historical actor fields;
rewriting it would invalidate the chain. HMAC verification assumes its separate key
is protected. Independent checkpoints are needed to detect rollback of a matched
DB/key pair. History retention is bounded.

Snapshots contain operational state, not private certificate keys or audit keys.
Old account files, if present in an existing state volume, are neither opened nor
executed; the application does not need them. Volume data is not deleted as part of
the code upgrade. Credential backup, CA/CRL lifecycle, external audit checkpoints and
physical-process safeguards remain deployment responsibilities.

## Network exposure and dynamic selection
Default Compose exposes HTTP on all IPv4 interfaces. There is deliberately no
login or role gate. Anyone with network reachability can use the console.
WORKBENCH_ALLOWED_HOSTS defaults to *, with optional explicit host restriction;
Origin and cross-site mutation checks remain independent. Manage network reachability.

Empty allowed_networks means unrestricted destinations, not loopback-only.
Explicit CIDRs are enforced on resolved DNS addresses. One permitted address is
used per request; mutation errors are not retried on other DNS addresses.
Connection bookmarks can be edited without restarting the application; the
current target stays browser-local. Network rebind can stop COV and resets
volatile object state; it is not a transparent failover operation.
