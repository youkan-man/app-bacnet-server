# UI structure and review contract — 0.5

## Task boundaries

The previous shell repeated the same connection identity in the header, context
strip and form, mixed an address book with a separate local-transport editor, and
inserted creation/detail forms into lists. These are removed, not covered by help
text. This change preserves account-free access, LAN binding, multiple hosted
Devices and the existing BACnet operations.

Navigation is grouped into 接続, データ操作, 機器機能, 保守 and 開発. The server opens
its published-device list; the client opens saved connections. User identity is
not involved. The selected Device/connection appears once in the side pane.
The content heading is in normal document flow and does not follow scrolling.
Small screens have a full navigation state that replaces, rather than overlays or
pushes down, the content. Every route retains its role boundary.

## Route ownership

List pages do not contain editor forms or drawers. Device creation/edit, object
creation/edit/details and connection edit have separate hash routes and one Back
link. Back restores list state; direct object-detail and connection-edit routes
load the selected context. Switching context cannot redirect an outstanding
mutation. Outcomes occupy the non-sticky heading row (a compact reserved row on narrow
screens), so success/error messages do not displace the current action. Server
local connection settings are a primary route, without a Back link to itself.
The local BACnet endpoint occupies a full mobile diagnostic row. No confirmation/unload modal or account UI exists.

Certificates, backups, audit history and communication diagnostics are distinct
tasks. Native MS/TP configuration is edited only in BACnet connection settings,
not again in the advanced JSON editor. The latter remains an explicitly advanced
whole-profile editor, not the primary workflow.

## Single connection operation

The connection editor owns name, remote endpoint/Device ID, transport and local
interface together. Only fields used by that transport/mode are enabled and
shown. `保存して接続` calls one endpoint. It opens the requested local transport
and commits the saved connection and profile in a single SQLite transaction.
Conflicts or bind failures retain saved configuration and restore the previous
running transport when possible. Failed restoration is reported, not hidden.
Remote response/physical reachability is never inferred just from a bound socket.

Saved selection stays browser-local. Activating a saved connection applies its
stored local settings; changing only the remote peer with an unchanged local
binding does not restart it. Legacy destination-only entries stay readable and
are upgraded through the same editor. Network ACLs and server process settings
remain distinct from per-connection transport settings.

## Skill provenance

The task refreshed the Gateway assets instructions, discovered HostHub and the
Skill Server through the active task relay, queried the unfiltered catalog and
retrieved `frontend-ui-constraints`, default version 1. Archive SHA-256:
`ccec9143e4efdc7061c71308734545a91f8a3dbaebb87cea0d143f584a8f73ec`.
The archive is task-temporary, not vendored into these repositories. Private
service addresses and credentials are not copied into this document.

## Acceptance evidence

`tests/test_connection_setup.py` covers the single endpoint, unchanged-link
selection, stale revisions, conflicts during rebind, rollback and reads from two
actual UDP peers. UI structural checks enforce categories, distinct editors,
absence of duplicate connection controls, normal-flow header and no dialogs.

All existing wire/browser/Docker workflows remain enabled. The additional
`scripts/browser_ui_review.py` visits every role-visible route in desktop/mobile,
opens editors, exercises browser Back/direct URLs, conditional fields, stable
outcomes, menu/theme/enlarged text and captures the actual pages. A successful
capture is not a visual sign-off: final images must be opened and examined, and
any defects fixed and re-captured before merging. Final PR records the exact run,
reviewed images and any remaining limits.
