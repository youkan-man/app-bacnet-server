# Hosted devices and shared operation context — 0.4

## Server workflow

The server starts on **Hosted devices**, not client discovery. Each listed Device
has its own Device ID, local transport, objects, runtime status, persisted data,
audit chain and SC credentials. The existing state volume is preserved as the
primary device (`default`). Create additional devices, select **Manage**, add
objects, and publish or stop each device independently. Up to 32 hosted devices
are supported in one application process.

Creation inherits the selected device's network configuration once. IPv4/IPv6 UDP
ports are selected from those not already assigned to configured devices. This
is not a claim that an OS port is available: bind errors are reported on publish.
Set the actual local NIC/port in **Connection and network** for the selected device.
The local address must exist in the container/host namespace. SC identities are
regenerated; issue each device its own operational certificate. A physical MS/TP
TTY can have only one running owner, not multiple virtual masters on one descriptor.

Object configuration is persistent and edited while that device is stopped.
Present values can be updated while running; commandable outputs use the priority
array, and actual incoming BACnet reads and COV observe those changes. Live sensor
values/priority slots are not silently made persistent. Restart loads the configured
initial values. Network writes remain controlled by the device's protocol setting,
not a user login/role system.

Deleting an added device stops only that runtime and archives its membership.
Its state directory is retained; it is not recursively erased. The primary device
owns the legacy root store and can be stopped/edited but is not deleted through
this UI. Do not share one state volume between multiple application processes.
Autostart is explicit per Device. Failure of one device to bind does not prevent
other devices or the HTTP console from being available.

## Request and persistence ownership

The root SQLite registry stores device membership/autostart. Added devices keep
`devices/<opaque-id>/workbench.sqlite3` and their own SC directory. Callers cannot
supply filesystem paths or create arbitrary IDs. A revision guards configuration
updates and removals. Duplicate configured Device IDs and simultaneous conflicting
UDP/SC/TTY bindings are rejected before starting.

Browser selection travels in `X-Workbench-Device`, or `host_device` for an SSE
stream. Every handler resolves its runtime/store from that request. There is no
server-global active selection, so two browsers can manage different devices.
Missing/removed IDs return an explicit error rather than operating on the default.
Snapshots and audit views cover the **selected device**, not an aggregate fleet
backup; its credentials and root membership registry are not exported as that
snapshot. The context bar names the current device on every operation page.

## Client workflow

Set local BACnet communication in **Connection and network** and save destinations
there. The top context selector is the single selected destination for discovery,
objects, writes, COV, alarms, schedules, TrendLog, File and the service console.
These pages have no other address/NIC input and never require retyping a network.
Selecting a discovered Device registers/uses its endpoint and Device ID. Network
broadcast discovery uses the already-configured local transport and explicit
broadcast setting, not a second network field. Different transport families must
still be selected/configured explicitly.

The selected destination ID is retained per browser and looked up from the current
address book. Editing/removing it invalidates stale object and service results;
there is no silent fallback to a hardcoded localhost. Existing COV subscriptions
remain attached to the endpoint they subscribed to and are shown with their source.

## No confirmation modals

There is no dialog, browser confirm/alert/prompt, or before-unload prompt. Explicit
buttons execute directly, use pending states to prevent duplicate clicks, and report
outcomes inline. Existing backend schema checks, protocol write arming, CAS and
transport constraints are retained. This is not another login/permission layer.
Profile/network/service form drafts use tab-local session storage scoped to the
selected device/destination. A stale profile/network draft retains its base revision
and is rejected on conflict rather than overwriting newer settings. Certificate
private keys and imported backups are not persisted by the draft mechanism.

## Evidence boundary

Tests use independent real BACnet/UDP peers to verify multiple Device IDs,
read/write isolation, per-device stop, persistent objects, restart and request-scoped
selection. Browser tests create/publish two actual hosted devices and operate them
from the client through the common destination selector. These are not mock API
responses. Physical RS-485 and third-party hardware qualification remain separate.
