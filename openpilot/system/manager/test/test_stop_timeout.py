"""A process stuck in D state survives SIGKILL for a while; stop() must not wait forever."""
import os
import signal
import time
from multiprocessing import Process

from openpilot.system.manager.process import ManagerProcess


class StuckProcess:
  """Stands in for a child the kernel won't kill yet: exitcode stays None."""
  def __init__(self):
    self.pid = os.getpid()  # our own pid: signals are intercepted below
    self.exitcode = None


class P(ManagerProcess):
  name = "stuck"
  def start(self):
    pass


def test_stop_gives_up_after_sigkill(monkeypatch):
  sent = []
  p = P()
  p.proc = StuckProcess()
  monkeypatch.setattr(p, "signal", lambda sig: sent.append(sig))
  t = time.monotonic()
  ret = p.stop()
  dt = time.monotonic() - t
  assert signal.SIGKILL in sent
  assert ret is None
  assert 9.0 < dt < 15.0, dt
  assert p.proc is not None and p.shutting_down  # kept, so it is not started twice


def _sleepy():
  time.sleep(30)


def test_stop_normal_process_still_reaped():
  p = P()
  p.proc = Process(target=_sleepy)
  p.proc.start()
  time.sleep(0.3)
  ret = p.stop()
  assert ret is not None
  assert p.proc is None
