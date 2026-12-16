"""updated only works when Settings asks (SIGUSR1 = check, SIGHUP = download)."""
import os
import subprocess
import sys
import time

import pytest

from openpilot.common.params import Params

HERE = os.path.dirname(os.path.abspath(__file__))
DRIVER = os.path.join(HERE, "manual_updates_driver.py")
UPDATED = os.path.join(os.path.dirname(HERE), "updated.py")


class Driver:
  def __init__(self, tmp_path):
    self.tmp = str(tmp_path)
    self.log = os.path.join(self.tmp, "calls.log")
    env = dict(os.environ, DRIVER_LOG=self.log, DRIVER_TMP=self.tmp,
               UPDATER_LOCK_FILE=os.path.join(self.tmp, "lock"), UPDATER_STAGING_ROOT=os.path.join(self.tmp, "staging"))
    self.p = subprocess.Popen([sys.executable, DRIVER], env=env, stdin=subprocess.PIPE, text=True)
    time.sleep(1.0)  # let it start and install its signal handlers

  def send(self, cmd):
    self.p.stdin.write(cmd + "\n")
    self.p.stdin.flush()

  def calls(self):
    if not os.path.exists(self.log):
      return []
    with open(self.log) as f:
      return f.read().split()

  def wait_for(self, pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
      if pred(self.calls()):
        return True
      time.sleep(0.05)
    return False

  def close(self):
    self.p.kill()
    self.p.wait()


@pytest.fixture
def params():
  p = Params()
  p.put_bool("DisableUpdates", False)
  yield p
  p.put_bool("DisableUpdates", False)


def test_nothing_runs_until_asked_then_check_and_download(tmp_path, params):
  d = Driver(tmp_path)
  try:
    time.sleep(2.0)  # anything automatic would show up here
    assert d.calls() == []

    d.send("check")  # Settings > software > check for update
    assert d.wait_for(lambda c: "check" in c)
    time.sleep(0.5)
    assert d.calls() == ["init_overlay", "check"], d.calls()

    d.send("download")  # Settings > software > download update
    assert d.wait_for(lambda c: "fetch" in c)
    time.sleep(0.5)
    assert d.calls() == ["init_overlay", "check", "init_overlay", "check", "fetch"], d.calls()

    time.sleep(1.5)  # quiet again afterwards
    assert len(d.calls()) == 5
    assert d.p.poll() is None
  finally:
    d.close()


def test_failed_check_keeps_the_overlay(tmp_path, params):
  d = Driver(tmp_path)
  try:
    overlay_init = tmp_path / ".overlay_init"
    d.send("fail")
    d.send("check")
    assert d.wait_for(lambda c: "check" in c)
    time.sleep(0.5)
    assert overlay_init.exists()
    # the next request still works
    d.send("check")
    assert d.wait_for(lambda c: c.count("check") == 2)
  finally:
    d.close()


def test_disable_updates_still_exits(tmp_path, params):
  params.put_bool("DisableUpdates", True)
  env = dict(os.environ, UPDATER_LOCK_FILE=str(tmp_path / "lock"), UPDATER_STAGING_ROOT=str(tmp_path / "staging"))
  r = subprocess.run([sys.executable, UPDATED], env=env, capture_output=True, timeout=30)
  assert r.returncode == 0
