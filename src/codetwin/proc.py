"""Run a test runner so that a timeout ends everything it started, not only the direct child."""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from typing import Any

_GRACE = 3.0       # seconds an interrupted runner gets to clean up (fixtures, containers) before it is killed
_DRAIN = 5.0       # seconds to collect the output of a killed runner

_live: set[subprocess.Popen] = set()
_lock = threading.RLock()      # reentrant: a signal handler may call kill_all() while its thread holds it
_stopped = threading.Event()
_starting = False              # the main thread is between starting a runner and registering it
_deferred: list[int] = []      # stop signals that arrived meanwhile


class Stopped(RuntimeError):
    """No new runner is started once kill_all() was called."""


def _signal_group(p: subprocess.Popen, sig: int) -> None:
    if sys.platform != "win32":
        with contextlib.suppress(OSError):  # already gone
            os.killpg(p.pid, sig)           # the child leads its own group (start_new_session)


def _kill_tree(p: subprocess.Popen) -> None:
    if sys.platform == "win32":
        with contextlib.suppress(OSError):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, check=False)
    else:
        _signal_group(p, signal.SIGKILL)
    p.kill()


def _interrupt(running: list[subprocess.Popen]) -> None:
    """Like Ctrl-C in a terminal first, so that the runners can clean up; then kill whatever is left."""
    try:
        if sys.platform != "win32":
            for p in running:
                _signal_group(p, signal.SIGINT)
            end = time.monotonic() + _GRACE
            for p in running:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.wait(max(0.0, end - time.monotonic()))
    finally:                               # a second Ctrl-C ends the wait, not the kill
        for p in running:
            _kill_tree(p)


def kill_all() -> None:
    """End every runner still going and start no new one. A runner has its own process group, so a signal to
    CodeTwin does not reach it by itself: call this when CodeTwin is interrupted or told to stop."""
    with _lock:
        _stopped.set()
        running = list(_live)
    _interrupt(running)


def resume() -> None:
    """Allow runners again after kill_all(), for a process that lives on."""
    _stopped.clear()


def forward_signals() -> None:
    """On SIGTERM or SIGHUP end the runners, then die of the signal as before. Only replaces the default action
    (under nohup SIGHUP stays ignored), and only the main thread can."""
    if threading.current_thread() is not threading.main_thread():
        return

    def stop(signum: int, _frame: Any) -> None:
        if _starting:                      # kill_all() would miss the runner: deliver again once it is registered
            _deferred.append(signum)
            return
        kill_all()
        signal.signal(signum, signal.SIG_DFL)
        signal.raise_signal(signum)

    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None and signal.getsignal(sig) == signal.SIG_DFL:
            signal.signal(sig, stop)


def run_tree(argv: list[str], *, timeout: float | None = None, capture_output: bool = False,
             **kwargs: Any) -> subprocess.CompletedProcess:
    """`subprocess.run(..., check=False)`, except that a timeout or an interrupt ends the whole process tree."""
    global _starting
    main = threading.current_thread() is threading.main_thread()      # where signal handlers run
    if capture_output:
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with _lock:                    # checked and registered in one step: no runner slips past kill_all()
        if _stopped.is_set():
            raise Stopped("test runners are being stopped")
        _starting = main or _starting
        try:
            p = subprocess.Popen(argv, start_new_session=True, **kwargs)
            _live.add(p)
        finally:
            if main:
                _starting = False
                while _deferred:
                    signal.raise_signal(_deferred.pop())
    with p:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as e:
            _kill_tree(p)
            try:
                e.stdout, e.stderr = p.communicate(timeout=_DRAIN)
            except subprocess.TimeoutExpired as late:     # a process that left the group still holds the pipes
                e.stdout, e.stderr = late.stdout, late.stderr
                for pipe in (p.stdout, p.stderr):
                    if pipe:
                        pipe.close()
            raise
        except BaseException:
            _interrupt([p])
            raise
        finally:
            with _lock:
                _live.discard(p)
    return subprocess.CompletedProcess(argv, p.returncode, out, err)
