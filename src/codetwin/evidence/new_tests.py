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

import subprocess
import tempfile
from pathlib import Path
from typing import Any


def check_new_tests(change: Any, timeout: int = 300) -> dict:
    """{fail_on_base, pass_on_base, not_loaded, summary} for the changed test files of `change` (a ChangeContext).

    `not_loaded`: the test file could not be run or collected on the base (for example it, or in a compiled language
    another file of its package, uses something the change adds, it timed out, or no runner is configured), so whether
    it fails there is not known."""
    lang, root, base = change.lang, Path(change.root), change.base
    tests = sorted(f for f, d in change.diff.items() if d.status != "D" and lang.is_test(f))
    if not tests:
        return {"fail_on_base": [], "pass_on_base": [], "not_loaded": [], "summary": "no changed test files"}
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
    fail = [t for t in tests if res.get(t) is False]
    passed = [t for t in tests if res.get(t) is True]
    unknown = [t for t in tests if res.get(t) is None]
    parts = [f"{len(fail)} fail on the base", f"{len(passed)} pass there too"]
    if unknown:
        parts.append(f"{len(unknown)} could not be run there")
    return {"fail_on_base": fail, "pass_on_base": passed, "not_loaded": unknown,
            "summary": f"{len(tests)} changed test files: " + ", ".join(parts)}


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
