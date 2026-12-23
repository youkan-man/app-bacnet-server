# Dynamic connection acceptance
HTTP defaults to 0.0.0.0 on TCP 8080/8081. BACnet uses a separately selected
local interface/address/UDP port or SC/MS/TP connection. Selecting another destination with the same local transport
does not restart HTTP or BACnet. Local transport changes restart only BACnet.

Network updates use the saved profile revision. Old configuration is not
overwritten until the candidate transport is ready. In-flight requests drain
without resending. New requests during transition return a concrete 409 error.
COV is cancelled and volatile object state is recreated. Failure retains the
original profile revision and attempts to restore the previous running transport.

Saved connections are shared SQLite records with independent revisions. Selection
is local to each browser; read/write requests still carry explicit destination
addresses. Deleting a bookmark does not cancel an existing COV subscription.

DNS is resolved for each IPv4/IPv6 request and checked against optional CIDRs.
Invalid URLs, embedded credentials, invalid ports and ambiguous IPv6 syntax are
rejected. Broadcast is a separate explicit discovery operation.

tests/test_networking.py exercises LAN Host/Origin behavior, direct no-login API,
persistent destination CRUD/conflicts, real UDP reads against two servers, DNS
lookup, revision conflicts, bind failure rollback, HTTP survival and draining.

scripts/browser_connections.py opens HTTP on a real non-loopback interface and
operates two independent BACnet peers. It edits/uses saved destinations, verifies
different read values, rebinds the local BACnet socket without changing Web origin,
verifies restoration after bind failure, and captures desktop/mobile screenshots.

Local interfaces come from the container/process network namespace, not the
browser's laptop. Remote device reachability still depends on OS routes,
firewall/VPN and subnet-appropriate BBMD/Foreign Device operation.

Unknown-device discovery never requires a saved destination. New local IPv4 profiles
use UDP 47808, and Who-Is uses the selected NIC/prefix broadcast domain. I-Am learns
the remote endpoint. Different UDP ports are separate BACnet/IP networks; changing
a local port is not a substitute for BBMD/Foreign Device topology.
