# Hosted devices and shared operation context — 0.4

## Server workflow

The server starts on **Hosted devices**, not client discovery. Each listed Device
has its own Device ID, local transport, objects, runtime status, persisted data,
audit chain and SC credentials. The existing state volume is preserved as the
primary device (`default`). Create additional devices, select **Manage**, add
objects, and publish or stop each device independently. There is no application-imposed 32-device quota. Each running device still needs
a nonconflicting actual UDP/SC/serial endpoint and available host resources.

Creation inherits the selected device's network configuration once. IPv4/IPv6 UDP
ports are selected from those not already assigned to configured devices. This
is not a claim that an OS port is available: bind errors are reported on publish.
Set the actual local NIC/port in **Connection and network** for the selected device.
The local address must exist in the container/host namespace. SC identities are
regenerated; issue each device its own operational certificate. A physical MS/TP
TTY can have only one running owner, not multiple virtual masters on one descriptor.

Ordinary object configuration can be persistently added, edited and removed while
publishing. The transport and unchanged object instances/current values remain
intact. Failed registry/storage updates restore the old objects and revision.
Changed objects use their newly configured values. Network/vendor/managed-behaviour
changes can re-open only that device; other devices keep running. Present-value
changes follow BACnet priority rules. No write-arming action, timer or global
accept_network_writes profile gate is used. Physical resource conflicts and
invalid protocol values remain errors, not UI-imposed stop requirements.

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

The client starts in discovery. Select a local NIC in the communication modal,
then send a Who-Is broadcast without registering a remote IP. I-Am supplies the
Device ID and source endpoint. Selecting a result saves/uses that endpoint for
object/property operations. Known endpoints may optionally be entered directly.
New IPv4 configurations use UDP 47808; persisted ports are never silently changed.
Broadcast is local to the configured BACnet/IP network. Routed discovery requires
real BBMD/Foreign Device/routing configuration; it is not an IP-subnet scan.

The selected destination ID is retained per browser and looked up from the current
address book. Editing/removing it invalidates stale object and service results;
there is no silent fallback to a hardcoded localhost. Existing COV subscriptions
remain attached to the endpoint they subscribed to and are shown with their source.

## Context menus, modals and keyboard operation

Short editor/detail operations use a native modal over the existing list. Major
work areas remain pages. A visible row action menu is also available by right-click
and Shift+F10. Arrows/Home/End navigate, Enter activates and Esc dismisses the menu
or modal. Focus returns to the initiating record. Native dialog focus containment
and Ctrl/Cmd+Enter form submission are covered by browser tests.

There is no confirmation/unload prompt or login layer. Pending states prevent
sending an operation twice; CAS preserves concurrent edits. Drafts are tab-local
and scoped to each device/connection, including independent duplicate drafts.
Certificate private keys and imported backups are never saved as form drafts.

## Evidence boundary

Tests use independent real BACnet/UDP peers to verify multiple Device IDs,
read/write isolation, per-device stop, persistent objects, restart and request-scoped
selection. Browser tests create/publish two actual hosted devices and operate them
from the client through the common destination selector. These are not mock API
responses. Physical RS-485 and third-party hardware qualification remain separate.
