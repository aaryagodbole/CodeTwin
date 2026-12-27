"""A timeout ends the whole process tree of a test runner (#133)."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from codetwin import proc
from codetwin.proc import run_tree

# the child starts a grandchild that says it is up, writes a second file later, then waits far longer than the limit
_GRANDCHILD = ("import time, pathlib, sys; m = pathlib.Path(sys.argv[1]); m.with_suffix('.up').write_text(''); "
               "time.sleep(4); m.write_text('alive')")
_CHILD = ("import subprocess, sys, time; "
          f"subprocess.Popen([sys.executable, '-c', {_GRANDCHILD!r}, sys.argv[1]]); time.sleep(30)")


@pytest.mark.skipif(os.name == "nt", reason="uses the POSIX process group")
def test_timeout_kills_grandchildren(tmp_path: Path) -> None:
    mark = tmp_path / "alive"
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_tree([sys.executable, "-c", _CHILD, str(mark)], timeout=3, capture_output=True, text=True)
    assert time.monotonic() - began < 15          # the grandchild holds the pipes: it must not be waited for
    assert mark.with_suffix(".up").exists()       # it did start, so there was something to kill
    time.sleep(4.5)
    assert not mark.exists()


def test_result_is_that_of_subprocess_run() -> None:
    r = run_tree([sys.executable, "-c", "print('hi'); raise SystemExit(3)"], capture_output=True, text=True)
    assert (r.returncode, r.stdout.strip(), r.stderr) == (3, "hi", "")


@pytest.mark.skipif(os.name == "nt", reason="uses the POSIX process group")
def test_a_process_that_left_the_group_does_not_block_the_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proc, "_DRAIN", 0.5)
    holder = "import time; time.sleep(8)"
    child = (f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {holder!r}], "
             "start_new_session=True); time.sleep(30)")
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_tree([sys.executable, "-c", child], timeout=2, capture_output=True, text=True)
    assert time.monotonic() - began < 7


def test_nothing_starts_after_kill_all() -> None:
    proc.kill_all()
    try:
        with pytest.raises(proc.Stopped):
            run_tree([sys.executable, "-c", "pass"])
    finally:
        proc.resume()


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX signals")
def test_sigterm_ends_the_runner_after_its_cleanup(tmp_path: Path) -> None:
    up, cleaned = tmp_path / "up", tmp_path / "cleaned"
    runner = ("import pathlib, signal, sys, time\n"
              "signal.signal(signal.SIGINT, signal.default_int_handler)\n"     # ignored in a shell's `&` job
              "try:\n    pathlib.Path(sys.argv[1]).write_text(''); time.sleep(30)\n"
              "except KeyboardInterrupt:\n    pathlib.Path(sys.argv[2]).write_text('')\n")
    supervisor = ("import sys; from codetwin import proc; proc.forward_signals(); "
                  f"proc.run_tree([sys.executable, '-c', {runner!r}, sys.argv[1], sys.argv[2]])")
    with subprocess.Popen([sys.executable, "-c", supervisor, str(up), str(cleaned)]) as p:
        end = time.monotonic() + 20
        while not up.exists() and time.monotonic() < end:
            time.sleep(0.05)
        p.terminate()
        assert p.wait(20) == -signal.SIGTERM
    assert cleaned.exists()


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX signals")
def test_sigterm_while_a_runner_is_starting_still_ends_it(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    supervisor = (
        "import os, pathlib, signal, subprocess, sys\n"
        "from codetwin import proc\n"
        "proc.forward_signals()\n"
        "class Popen(subprocess.Popen):\n"
        "    def __init__(self, *a, **k):\n"
        "        super().__init__(*a, **k)\n"
        "        pathlib.Path(sys.argv[1]).write_text(str(self.pid))\n"
        "        os.kill(os.getpid(), signal.SIGTERM)\n"       # started, not yet registered
        "subprocess.Popen = Popen\n"
        "proc.run_tree([sys.executable, '-c', 'import time; time.sleep(30)'])\n")
    r = subprocess.run([sys.executable, "-c", supervisor, str(pidfile)], timeout=30, check=False)
    assert r.returncode == -signal.SIGTERM
    end = time.monotonic() + 10
    while time.monotonic() < end:          # gone, or reaped by init shortly
        try:
            os.kill(int(pidfile.read_text()), 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("the runner outlived its supervisor")
