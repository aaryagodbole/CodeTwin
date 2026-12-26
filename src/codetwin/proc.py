"""Run a test runner so that a timeout ends everything it started, not only the direct child."""
from __future__ import annotations

import os
import signal
import subprocess
import threading
from typing import Any

_live: set[subprocess.Popen] = set()
_lock = threading.Lock()


def _kill_tree(p: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, check=False)
        else:
            os.killpg(p.pid, signal.SIGKILL)     # the child leads its own group (start_new_session)
    except OSError:
        pass                                     # already gone
    p.kill()


def kill_all() -> None:
    """End every runner still going. A runner has its own process group, so Ctrl-C does not reach it by itself:
    call this when the thread waiting for it is not the one interrupted."""
    with _lock:
        running = list(_live)
    for p in running:
        _kill_tree(p)


def run_tree(argv: list[str], *, timeout: float | None = None, capture_output: bool = False,
             **kwargs: Any) -> subprocess.CompletedProcess:
    """`subprocess.run(..., check=False)`, except that a timeout or an interrupt kills the whole process tree."""
    if capture_output:
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with subprocess.Popen(argv, start_new_session=True, **kwargs) as p:
        with _lock:
            _live.add(p)
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as e:
            _kill_tree(p)
            out, err = p.communicate()
            e.stdout, e.stderr = out, err
            raise
        except BaseException:
            _kill_tree(p)
            raise
        finally:
            with _lock:
                _live.discard(p)
    return subprocess.CompletedProcess(argv, p.returncode, out, err)
