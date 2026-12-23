# UI structure — discovery-first operational workspace

The client begins in **機器を探す**, without saved peers or prior remote IP entry.
The local-transport modal owns NIC/IP/prefix/UDP settings. Applying it sends
Who-Is; only real I-Am replies become device rows. Explicit known-IP registration
remains optional. The server begins in **公開デバイス**.

The palette is white/light gray with restrained blue actions. There is no dark
startup theme or theme toggle. The content heading is not sticky. Navigation is
grouped by task. Authentication and certificate features are not expanded here.

Major work areas are pages; device/object addition/editing, properties, connection
settings and event details are native modals over the list. Search, selection and
scroll survive dismissal. Close/Esc returns focus to the originating row. A visible
row **操作** menu supports pointer, right-click and Shift+F10. Arrows/Home/End,
Enter and Esc follow menu semantics. Ctrl/Cmd+Enter submits the focused form.
No blocking confirmation or unload prompts are added.

Publishing does not disable object editors or creation of other devices. Ordinary
point edits update the live registry while retaining unchanged object instances
and the communication link. Transport or managed-behaviour changes can reconnect
only the affected runtime. Write buttons follow actual readiness, input validity
and pending requests, not a timer, app-wide lease or role gate.

## Skill provenance and evidence

The frontend-ui-constraints skill previously retrieved through Host Hub / Skill
Server (archive SHA-256 ccec9143e4efdc7061c71308734545a91f8a3dbaebb87cea0d143f584a8f73ec)
requires task-appropriate interaction patterns and inspection of actual screenshots.
This change replaces the previous blanket page-navigation interpretation.

The discovery-first browser test uses independent real UDP processes, captures
broadcast discovery, reads using the learned address, operates menus/modals by
keyboard, writes without an arm action, and adds objects/devices during publication.
Unit/wire tests also verify live-update rollback and independent device state.
Existing browser workflows remain enabled. Screenshots must be opened and inspected
from the final tested commit; a successful screenshot file is not visual sign-off.
Physical devices, physical RS-485 and BTL certification remain separate work.
