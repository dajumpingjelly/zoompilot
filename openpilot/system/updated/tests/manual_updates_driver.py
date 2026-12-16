"""Runs updated.main() in a subprocess with the overlay, git and network steps replaced by log lines.
Commands on stdin: "check" sends SIGUSR1, "download" sends SIGHUP, "fail" makes the next check fail."""
import os
import signal
import subprocess
import sys
import threading

import openpilot.system.updated.updated as updated

LOG = os.environ["DRIVER_LOG"]
TMP = os.environ["DRIVER_TMP"]
FAIL = os.path.join(TMP, "fail")


def note(s):
  with open(LOG, "a") as f:
    f.write(s + "\n")


updated.OVERLAY_INIT = type(updated.OVERLAY_INIT)(os.path.join(TMP, ".overlay_init"))
updated.OVERLAY_INIT.touch()
updated.FINALIZED = os.path.join(TMP, "finalized")
updated.LOCK_FILE = os.path.join(TMP, "lock")
updated.STAGING_ROOT = os.path.join(TMP, "staging")
updated.system_time_valid = lambda: True
updated.init_overlay = lambda: note("init_overlay")
updated.set_consistent_flag = lambda c: note(f"consistent={c}")
updated.Updater.set_params = lambda *a, **k: None


def check(self):
  note("check")
  if os.path.exists(FAIL):
    os.remove(FAIL)
    raise subprocess.CalledProcessError(128, ["git", "ls-remote"])


updated.Updater.check_for_update = check
updated.Updater.fetch_update = lambda self: note("fetch")


def commands():
  for line in sys.stdin:
    cmd = line.strip()
    if cmd == "check":
      os.kill(os.getpid(), signal.SIGUSR1)
    elif cmd == "download":
      os.kill(os.getpid(), signal.SIGHUP)
    elif cmd == "fail":
      open(FAIL, "w").close()


threading.Thread(target=commands, daemon=True).start()
updated.main()
