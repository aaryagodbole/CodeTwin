"""A timeout ends the whole process tree of a test runner (#133)."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from codetwin.proc import run_tree

# the child starts a grandchild that writes a file after two seconds, then waits far longer than the limit
_GRANDCHILD = "import time, pathlib, sys; time.sleep(2); pathlib.Path(sys.argv[1]).write_text('alive')"
_CHILD = ("import subprocess, sys, time; "
          f"subprocess.Popen([sys.executable, '-c', {_GRANDCHILD!r}, sys.argv[1]]); time.sleep(30)")


@pytest.mark.skipif(os.name == "nt", reason="uses the POSIX process group")
def test_timeout_kills_grandchildren(tmp_path: Path) -> None:
    mark = tmp_path / "alive"
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_tree([sys.executable, "-c", _CHILD, str(mark)], timeout=1, capture_output=True, text=True)
    assert time.monotonic() - began < 10          # the grandchild holds the pipes: it must not be waited for
    time.sleep(2.5)
    assert not mark.exists()


def test_result_is_that_of_subprocess_run() -> None:
    r = run_tree([sys.executable, "-c", "print('hi'); raise SystemExit(3)"], capture_output=True, text=True)
    assert (r.returncode, r.stdout.strip(), r.stderr) == (3, "hi", "")
