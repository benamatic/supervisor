# Linux provider notes for guest QA

This file is the Linux adapter reference. QA follows the platform-neutral
`guest-qa.md` and uses the candidate-bound live report supplied for the run.

The Linux desktop provider installs an AppImage at `{app}/application` and
launches it with `--appimage-extract-and-run` to avoid FUSE mounts. Interactive
jobs execute as the restricted test account on the configured desktop. Set
`GTK_MODULES=gail:atk-bridge` and `NO_AT_BRIDGE=0`. A one-job observation can
use `dbus-run-session --` around both the observer and app. Use the persistent
bus procedure below whenever the approved test calls for a recovery exchange.
`SQA_APP_ROOT`, `SQA_JOB_ROOT` and `SQA_EVIDENCE_ROOT` name
the installed app, job files and retained evidence directory.

PyAT-SPI roles come from `getRoleName()`. GTK top-level windows may have role
`frame`; identify them by observed accessible name and role. Read text through
`queryText().getText(0, -1)` or `queryEditableText().getText(0, -1)`. Do not
assume `Accessible.characterCount` or `roleName` exists. To locate editable
controls, call `queryEditableText()` on candidate text nodes and keep those
where it succeeds. The readiness report's `editable_text` label is generated
by the probe. PyAT-SPI's `listInterfaces()` uses its own names. Use
`queryAction()` for supported buttons. Bound waits and retain process output,
screenshots and tree evidence when an operation fails.

For a recovery exchange, keep a private session bus and the launched app alive
across the two jobs. A restricted-user `dbus-daemon --session --fork
--print-address=1 --print-pid=1` supplies the bus address and PID. Set
`os.environ["DBUS_SESSION_BUS_ADDRESS"]` to the address before importing
pyatspi and launching the app. Both processes inherit that address. Run the
job directly through the guest Python executable. The `dbus-run-session`
wrapper shuts down its bus when the first job exits and breaks recovery.
Redirect the app and daemon streams so the guest runner can finish the job
while the app stays up. Record a unique session handle in the miss output.
Store the address and owned process identity in the restricted lease home
outside the per-job directory. The next job reads the handle, restores the
address before importing pyatspi, and attaches to that same bus and app.
Choose the recovery action after inspecting the fresh tree. The disposable VM
lifecycle closes the app and bus after the final observation.
Supervisor supplies a private HOME and XDG cache directory for interactive jobs
through the lease. Keep these variables unchanged in both observers. The
accessibility socket must survive removal of the first job's temporary work
directory. The disposable guest lifecycle removes the private home.

Start the AppImage in its own process group. The extract-and-run launcher can
leave a child holding output pipes after its parent exits; terminate the group,
wait for it, and only then collect output. A measured behavioral mismatch is a
successful observation with its actual value; reserve nonzero observer exits
for failures that prevent measurement.
