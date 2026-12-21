# BACnet/SC operations

Use Python 3.13+ and the pinned websockets/cryptography packages. The app validates
an operational certificate's validity, its private-key match and the issuer trust
set, then uses upstream BACpypes3's mutual TLS and direct-issuer checks. Minimum TLS
version is 1.3. Trust is BACnet/SC issuer-based rather than an HTTPS browser hostname
identity model. The profile must contain a stable device UUID and a unique 6-byte
VMAC, and primary/failover WSS hub endpoints within the allowed IP CIDRs.

Configure WORKBENCH_SC_CREDENTIALS_DIR as a writable operator-controlled directory
owned by the application user. compose.sc.yaml uses /var/lib/bacnet/sc in the state
volume. Stop communication before editing the SC profile or credentials. Generate
one pending CSR in the GUI, have it signed by the deployment's CA, paste the signed
certificate and issuer certificates, and activate. A different public key, invalid
trust or expired certificate rejects activation without replacing the active pointer.
Private keys never appear in an HTTP response, an audit record or a Workbench snapshot.

An existing operator-provisioned bundle may use cert.pem, key.pem and issuers.pem
in that directory. Optional revocations.pem is loaded with leaf CRL checking. The
operator owns CRL freshness/distribution and should test revocation before production.
Activation creates immutable generation directories and switches active.json only
when validation succeeds. The maximum retained generation count is 16; archive old
inactive generations explicitly on the host. Do not delete the active generation.
A backup of operational credentials must be protected outside the public repository.

The runtime refuses implicit HTTP(S)/ALL proxy environment variables. IPv4/IPv6
literal hub addresses are supported; DNS resolution and proxy traversal are not a
fallback. Connection failure never downgrades to plain WebSockets or BACnet/IP.
Readiness reports SC reconnecting instead of claiming a functioning link. The stack
owns reconnect/failover and SC protocol state.

Tests create ephemeral **test-only** CA/node credentials in temporary directories,
start real upstream SC hubs, exchange BACnet requests, terminate the primary hub,
and verify communication on the failover hub. These tests are not a deployed CA,
hub service, third-party interoperability certificate or BTL test report.
