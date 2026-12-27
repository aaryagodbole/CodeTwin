"""Do the change's new tests fail without the change? (#124)

A test added or edited with a change should fail on the base commit and pass with the change: that is how
SWE-bench builds its tasks (FAIL_TO_PASS). A new test that already passes on the base confirms behaviour that existed
before; in the study, changes with such tests caught fewer seeded faults (RQ3).

The check runs the changed test files in a scratch copy of the working tree in which every changed source file is put
back as it was at the base: modified and deleted files are restored, added ones removed, renames undone. The test
files themselves stay as they are now. Like `weakcheck`, it runs tests, so it is a separate step, never part of the
decision.

Only files of the project's language are put back (the files `Engine.changed()` lists): a change to a fixture or a
config file outside them stays in the copy.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

KINDS = ("fail_on_base", "pass_on_base", "not_loaded")


def changed_tests(change: Any) -> list[str]:
    """The new or edited test files of `change` that still exist."""
    return sorted(f for f, d in change.diff.items() if d.status != "D" and change.lang.is_test(f))


def _head(root: Path) -> str:
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


def _result(change: Any, res: dict[str, bool | None]) -> dict:
    """The result for `res` (changed test file -> passed on the base, or None), with the commits it is about."""
    out: dict = {"base": change.base, "head": _head(Path(change.root)),
                 "fail_on_base": sorted(t for t, ok in res.items() if ok is False),
                 "pass_on_base": sorted(t for t, ok in res.items() if ok is True),
                 "not_loaded": sorted(t for t, ok in res.items() if ok is None)}
    if not res:
        return {**out, "summary": "no changed test files"}
    parts = [f"{len(out['fail_on_base'])} fail on the base", f"{len(out['pass_on_base'])} pass there too"]
    if out["not_loaded"]:
        parts.append(f"{len(out['not_loaded'])} could not be run there")
    return {**out, "summary": f"{len(res)} changed test files: " + ", ".join(parts)}


def read_new_tests(path: str, change: Any) -> dict:
    """The result of `check_new_tests` that another job wrote to `path`, for the same `change`; ValueError if it is
    not that. The other job ran the pull request's code, so nothing but the outcome per known test file is taken."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"cannot read {path} as JSON ({e})") from None
    lists = [d.get(k) for k in KINDS] if isinstance(d, dict) else []
    if not lists or not all(isinstance(v, list) and all(isinstance(t, str) for t in v) for v in lists):
        raise ValueError(f"{path} is not the output of `codetwin newtests --json`")
    here = (change.base, _head(Path(change.root)))
    if (d.get("base"), d.get("head")) != here:
        raise ValueError(f"{path} was made for another change; this one is {here[0][:10]}..{here[1][:10]}")
    ok = {"fail_on_base": False, "pass_on_base": True, "not_loaded": None}
    if sorted(t for k in KINDS for t in d[k]) != changed_tests(change):
        raise ValueError(f"{path} does not list the changed test files of this change")
    return _result(change, {t: ok[k] for k in KINDS for t in d[k]})


def check_new_tests(change: Any, timeout: int = 300) -> dict:
    """{base, head, fail_on_base, pass_on_base, not_loaded, summary} for the changed test files of `change` (a
    ChangeContext whose diff goes up to the working tree, which is what the scratch copy starts from).

    `not_loaded`: the test file could not be run or collected on the base (for example it, or in a compiled language
    another file of its package, uses something the change adds, it timed out, or no runner is configured), so whether
    it fails there is not known."""
    lang, root, base = change.lang, Path(change.root), change.base
    tests = changed_tests(change)
    if not tests:
        return _result(change, {})
    with tempfile.TemporaryDirectory(prefix="codetwin-base-") as tmp:
        work = Path(tmp) / "repo"
        lang.make_copy(work)
        put_back = {f: d for f, d in change.diff.items() if not (lang.is_test(f) and d.status != "D")}
        # Two passes: remove every path the change added or renamed to first, then restore the base files. In one
        # pass, a rename a.py -> b.py followed by a new a.py would delete the a.py just restored.
        for f, d in put_back.items():
            if d.status == "A" or (d.status == "R" and d.old_path != f):
                _remove(work, f)
        for f, d in put_back.items():
            if d.status != "A":
                _restore(root, work, base, d.old_path or f)
        res = lang.run_tests(work, tests, timeout)
        for t in lang.not_built():         # it did not compile there, so no assertion of it failed
            if res.get(t) is False:
                res[t] = None
    return _result(change, {t: res.get(t) for t in tests})


def _inside(work: Path, path: str) -> Path:
    """`work / path`, refused when a symlinked parent folder would lead outside the scratch copy."""
    target = work / path
    if not target.parent.resolve().is_relative_to(work.resolve()):
        raise RuntimeError(f"{path}: a parent folder links outside the scratch copy; not restoring it")
    return target


def _remove(work: Path, path: str) -> None:
    target = _inside(work, path)
    if target.is_symlink() or target.is_file():
        target.unlink()


def _restore(root: Path, work: Path, base: str, path: str) -> None:
    """Put `path` back in the copy `work` with its bytes and file mode at `base`. A symlink in the copy (the working
    tree's, kept by make_copy) is replaced, never written through: that would change the real file it points to."""
    target = _inside(work, path)
    r = subprocess.run(["git", "ls-tree", base, "--", path], cwd=root, capture_output=True, text=True, check=False)
    mode = r.stdout.split(" ", 1)[0] if r.returncode == 0 and r.stdout else ""
    # The blob's bytes as stored at the base: text mode would turn LF into CRLF on Windows.
    blob = subprocess.run(["git", "show", f"{base}:{path}"], cwd=root, capture_output=True, check=False)
    if blob.returncode != 0:
        raise RuntimeError(f"git show {base[:12]}:{path} failed: {blob.stderr.decode(errors='replace').strip()}")
    if target.is_symlink() or target.exists():
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    if mode == "120000":                       # a symlink at the base: recreate the link, not a file
        target.symlink_to(blob.stdout.decode())
        return
    target.write_bytes(blob.stdout)
    if mode == "100755":
        target.chmod(target.stat().st_mode | 0o111)
