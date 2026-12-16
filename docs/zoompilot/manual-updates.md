# Manual updates only

Branch `manual-updates`, on top of zoompilot `develop` 48fb2d753c (2026.12.15).

## How it works, in plain English

Before, the updater checked for updates by itself: shortly after every start, then every 1.5 hours
(every 5 minutes after a failure). Each round it set up, and sometimes tore down and rebuilt, the
staging copy of openpilot under `/data/safe_staging`. On route 0000000f that teardown
(`sudo umount -l /data/safe_staging/merged`) got stuck, the manager waited forever for the updater to
die, and the car showed a communication error.

Now the updater does nothing on its own. After it starts it waits, with no timer, until you ask:

- **check for update** in Settings > software sends the updater a "check" signal (SIGUSR1). It sets up
  the staging copy if needed, asks the server what is new, and stops.
- **download update** (shown when the check found something) sends a "download" signal (SIGHUP). It
  checks, downloads, and prepares the update. It is installed on the next reboot, as before, and
  "install now" appears.
- Picking a **target branch** asks for a check, the same as before.

Nothing else starts a check or a download. A failed check or download no longer throws away the
staging copy, so the next request reuses it instead of unmounting and rebuilding it. A downloaded
update that is waiting for a reboot is no longer cancelled when the updater restarts.

If the updater (or any process) hangs in the kernel and ignores SIGKILL, the manager now waits at most
5 seconds after the SIGKILL, logs that it is still alive, and carries on. It keeps track of the stuck
process and does not start a second copy. Once the process finally dies, it is cleaned up and started
again if it should be running.

`DisableUpdates` works as before: with it set, the updater exits at start and the update buttons do
nothing.

## Files

| File | Change |
|---|---|
| openpilot/system/updated/updated.py | waits for a request from Settings instead of running on a timer; no startup invalidation of a waiting update; keeps the staging copy after a failure |
| openpilot/system/manager/process.py | the wait after SIGKILL is limited to 5 seconds |
| openpilot/system/updated/tests/test_manual_updates.py, manual_updates_driver.py | tests for the updater |
| openpilot/system/manager/test/test_stop_timeout.py | tests for the manager stop |
| docs/zoompilot/manual-updates.md | this note |

## Not tried on the device

Tested on a PC only: the updater ran with the overlay and git steps replaced by a log, and the
manager stop was tested with a stand-in for a stuck process.
