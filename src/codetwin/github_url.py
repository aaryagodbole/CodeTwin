"""Parse GitHub links safely into typed targets and fetch them into a local cache (#142).

Supports repository, ``tree``, ``blob``, ``pull/<n>``, ``commit``, and ``compare`` links under
``https://github.com/...``. Reuses ``codetwin.crossrepo.sources._git`` (which strips the seven
``GIT_*`` repository-location variables and sets ``protocol.ext.allow=never``, ``core.hooksPath=/dev/null``,
and ``advice.detachedHead=false``) and adds ``core.fsmonitor=false`` and ``submodule.recurse=false``.

Cache layout: ``fetch_github_target`` stores checkouts in a single mutable slot at
``cache_dir/<owner>/<repo>``. Each fetch stages into its own unique temporary directory and serializes
replacement of ``dest``, so a later fetch for another ref replaces the checkout in that slot. Callers
retaining a previous checkout across another fetch of the same repository should use a separate ``cache_dir``.

Size-limit note: ``max_bytes`` is monitored continuously by polling the staging directory while Git
subprocesses run (terminating the process tree immediately on overflow) and checked again after exit,
rather than enforced via an OS disk quota.
"""
from __future__ import annotations

import contextlib
import os
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlsplit

from codetwin import proc as proc_util
from codetwin.crossrepo import sources

TargetKind = Literal["repo", "tree", "blob", "pull", "commit", "compare"]

DEFAULT_TIMEOUT = 120
DEFAULT_MAX_BYTES = 500 * 1024 * 1024  # 500 MiB
_FETCH_DEPTH_STEP = 50
_MAX_DEEPEN_STEPS = 10
_POLL_INTERVAL = 0.02

_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO = re.compile(r"^[A-Za-z0-9._-]+$")
_HEX_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_CONTROL_OR_SPACE = re.compile(r"[\s\x00-\x1f\x7f]")

_DEST_LOCKS_GUARD = threading.Lock()
_DEST_LOCKS: dict[Path, threading.Lock] = {}


def _dest_lock(dest: Path) -> threading.Lock:
    key = dest.resolve()
    with _DEST_LOCKS_GUARD:
        lock = _DEST_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _DEST_LOCKS[key] = lock
        return lock


class GitHubURLError(ValueError):
    """Raised when a pasted URL is invalid, unsafe, or not a supported GitHub link."""


class GitHubFetchError(RuntimeError):
    """Raised when fetching a GitHub target fails, times out, or exceeds the size limit."""


class _SizeLimitError(GitHubFetchError):
    """Internal subclass so size-limit failures abort immediately without fallback fetches."""


def _validate_owner_repo(owner: str, repo: str) -> tuple[str, str]:
    if not isinstance(owner, str) or not isinstance(repo, str):
        raise GitHubURLError("owner and repo must be strings")
    if not _OWNER.match(owner):
        raise GitHubURLError(f"invalid GitHub owner: {owner!r}")
    if (
        not repo
        or repo in (".", "..")
        or repo.lower() == ".git"
        or "/" in repo
        or "\\" in repo
        or not _REPO.match(repo)
    ):
        raise GitHubURLError(f"invalid GitHub repository name: {repo!r}")
    return owner, repo


@dataclass(frozen=True)
class GitHubTarget:
    """Typed target parsed from a GitHub URL."""

    url: str
    kind: TargetKind
    owner: str
    repo: str
    refs: tuple[str, ...] = ()
    path: str | None = None
    pull_number: int | None = None
    raw_segments: tuple[str, ...] = field(default=(), repr=False, compare=False)

    def __post_init__(self) -> None:
        _validate_owner_repo(self.owner, self.repo)

    @property
    def clone_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}.git"


@dataclass(frozen=True)
class FetchedRepo:
    """Local cached checkout for a single mutable ``cache_dir/<owner>/<repo>`` slot."""

    target: GitHubTarget
    path: Path
    head_sha: str
    base_sha: str | None = None
    size_bytes: int = 0


def _validate_ref(ref: str, *, label: str = "ref") -> str:
    if (
        not ref
        or ref.startswith("-")
        or _CONTROL_OR_SPACE.search(ref)
        or ".." in ref
        or ref.startswith("/")
        or ref.endswith("/")
        or "//" in ref
        or ref.endswith(".lock")
        or any(ch in ref for ch in ("~", "^", ":", "?", "*", "[", "\\"))
    ):
        raise GitHubURLError(f"invalid {label}: {ref!r}")
    return ref


def _validate_subpath(parts: Iterable[str]) -> str | None:
    segs = list(parts)
    if not segs:
        return None
    for seg in segs:
        if not seg or seg in (".", "..") or seg.lower() == ".git" or "\\" in seg or _CONTROL.search(seg):
            raise GitHubURLError(f"invalid repository path segment: {seg!r}")
    return "/".join(segs)


def _split_compare(spec: str) -> tuple[str, ...]:
    if not spec:
        raise GitHubURLError("compare link is missing refs")
    if "..." in spec:
        left, _sep, right = spec.partition("...")
        if "..." in right:
            raise GitHubURLError(f"invalid compare specification: {spec!r}")
        return (_validate_ref(left, label="base ref"), _validate_ref(right, label="head ref"))
    if ".." in spec:
        left, _sep, right = spec.partition("..")
        if ".." in right:
            raise GitHubURLError(f"invalid compare specification: {spec!r}")
        return (_validate_ref(left, label="base ref"), _validate_ref(right, label="head ref"))
    return (_validate_ref(spec, label="head ref"),)


def parse_github_url(url: str) -> GitHubTarget:
    """Validate and parse a GitHub HTTPS link into a :class:`GitHubTarget`."""
    if not isinstance(url, str):
        raise GitHubURLError("URL must be a string")
    if not url or url != url.strip() or url.startswith("-") or _CONTROL_OR_SPACE.search(url):
        raise GitHubURLError("URL is empty, starts with '-', or contains whitespace or control characters")
    if "\\" in url:
        raise GitHubURLError("URL must not contain backslashes")

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as e:
        raise GitHubURLError(f"URL cannot be parsed: {e}") from e

    if parts.scheme.lower() != "https":
        raise GitHubURLError("only https://github.com/ URLs are accepted")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise GitHubURLError("credentials and userinfo are not allowed in the URL")
    if port is not None:
        raise GitHubURLError("explicit ports are not allowed in the URL")
    if (parts.hostname or "").lower() != "github.com":
        raise GitHubURLError("only github.com URLs are accepted")

    raw_segs = [unquote(s) for s in parts.path.strip("/").split("/") if s]
    for seg in raw_segs:
        if seg in (".", "..") or "/" in seg or "\\" in seg or _CONTROL.search(seg):
            raise GitHubURLError(f"invalid path segment in URL: {seg!r}")
    if len(raw_segs) < 2:
        raise GitHubURLError("URL must include both owner and repository name")

    owner = raw_segs[0]
    repo = raw_segs[1]
    if len(raw_segs) == 2 and repo.endswith(".git"):
        repo = repo[:-4]
    owner, repo = _validate_owner_repo(owner, repo)

    clean_url = f"https://github.com/{owner}/{repo}"
    if len(raw_segs) > 2:
        clean_url = f"{clean_url}/{'/'.join(raw_segs[2:])}"

    if len(raw_segs) == 2:
        return GitHubTarget(url=clean_url, kind="repo", owner=owner, repo=repo)

    kind_seg = raw_segs[2]
    rest = raw_segs[3:]

    if kind_seg == "tree":
        if not rest:
            raise GitHubURLError("tree link is missing a ref")
        ref = _validate_ref(rest[0])
        subpath = _validate_subpath(rest[1:])
        return GitHubTarget(
            url=clean_url,
            kind="tree",
            owner=owner,
            repo=repo,
            refs=(ref,),
            path=subpath,
            raw_segments=tuple(rest),
        )

    if kind_seg == "blob":
        if len(rest) < 2:
            raise GitHubURLError("blob link must include both a ref and a file path")
        ref = _validate_ref(rest[0])
        subpath = _validate_subpath(rest[1:])
        return GitHubTarget(
            url=clean_url,
            kind="blob",
            owner=owner,
            repo=repo,
            refs=(ref,),
            path=subpath,
            raw_segments=tuple(rest),
        )

    if kind_seg == "pull":
        if not rest or not rest[0].isdigit() or int(rest[0]) <= 0:
            raise GitHubURLError("pull link must include a positive PR number")
        if len(rest) > 2 or (len(rest) == 2 and rest[1] not in ("files", "commits")):
            raise GitHubURLError(f"unsupported pull link path: {'/'.join(rest)!r}")
        pr_num = int(rest[0])
        return GitHubTarget(
            url=f"https://github.com/{owner}/{repo}/pull/{pr_num}",
            kind="pull",
            owner=owner,
            repo=repo,
            refs=(f"refs/pull/{pr_num}/head",),
            pull_number=pr_num,
        )

    if kind_seg == "commit":
        if len(rest) != 1 or not _HEX_SHA.match(rest[0]):
            raise GitHubURLError("commit link must include a valid hex commit SHA")
        return GitHubTarget(
            url=clean_url,
            kind="commit",
            owner=owner,
            repo=repo,
            refs=(rest[0],),
        )

    if kind_seg == "compare":
        if not rest:
            raise GitHubURLError("compare link is missing refs")
        cmp_refs = _split_compare("/".join(rest))
        return GitHubTarget(
            url=clean_url,
            kind="compare",
            owner=owner,
            repo=repo,
            refs=cmp_refs,
        )

    raise GitHubURLError(f"unsupported GitHub link kind: {kind_seg!r}")


def _remaining(deadline: float) -> int:
    left = deadline - time.monotonic()
    if left <= 0:
        raise GitHubFetchError("operation timed out")
    return max(1, int(left) + (1 if left % 1 > 0 else 0))


def _dir_bytes(path: Path, *, deadline: float | None = None) -> int:
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        if deadline is not None:
            _remaining(deadline)
        root_p = Path(root)
        for name in files:
            if deadline is not None:
                _remaining(deadline)
            with contextlib.suppress(OSError):
                total += (root_p / name).stat(follow_symlinks=False).st_size
    return total


def _enforce_size(path: Path, max_bytes: int, *, deadline: float | None = None) -> int:
    size = _dir_bytes(path, deadline=deadline)
    if size > max_bytes:
        raise _SizeLimitError(f"repository exceeds size limit ({size} > {max_bytes} bytes)")
    return size


def _run_bounded_git(
    full_args: list[str],
    *,
    cwd: Path | None,
    deadline: float,
    watch_dir: Path,
    max_bytes: int,
) -> subprocess.CompletedProcess[str]:
    """Run git while polling staging size and deadline, killing the process tree immediately on overflow."""
    env = {k: v for k, v in os.environ.items() if k not in sources._GIT_LOCATION}
    proc = subprocess.Popen(
        full_args,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    out_chunks: list[str] = []
    err_chunks: list[str] = []

    def _drain(pipe: object, dest: list[str]) -> None:
        if pipe is None:
            return
        with contextlib.suppress(OSError, ValueError):
            dest.append(pipe.read())  # type: ignore[attr-defined]

    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()

    try:
        while proc.poll() is None:
            if time.monotonic() > deadline:
                raise GitHubFetchError("operation timed out")
            size = _dir_bytes(watch_dir, deadline=deadline)
            if size > max_bytes:
                raise _SizeLimitError(f"repository exceeds size limit ({size} > {max_bytes} bytes)")
            time.sleep(_POLL_INTERVAL)
    finally:
        if proc.poll() is None:
            proc_util._kill_tree(proc)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=2.0)
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                with contextlib.suppress(OSError):
                    pipe.close()

    _enforce_size(watch_dir, max_bytes, deadline=deadline)
    return subprocess.CompletedProcess(full_args, proc.returncode, "".join(out_chunks), "".join(err_chunks))


def _safe_git(
    args: list[str],
    cwd: Path | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    *,
    deadline: float | None = None,
    watch_dir: Path | None = None,
    max_bytes: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run git with hooks, ext:: transport, fsmonitor, and submodule recursion disabled via CLI flags,
    and with the seven repository-location ``GIT_*`` environment variables stripped by ``sources._git``."""
    hardened = ["-c", "core.fsmonitor=false", "-c", "submodule.recurse=false", *args]
    if watch_dir is not None and max_bytes is not None:
        eff_deadline = deadline if deadline is not None else (time.monotonic() + max(1, int(timeout)))
        return _run_bounded_git(
            [*sources._GIT, *hardened],
            cwd=cwd,
            deadline=eff_deadline,
            watch_dir=watch_dir,
            max_bytes=max_bytes,
        )
    return sources._git(hardened, cwd=cwd, timeout=max(1, int(timeout)))


def _resolve_remote(target: GitHubTarget, remote_url: str | Path | None) -> str:
    if remote_url is None:
        return target.clone_url
    if isinstance(remote_url, Path):
        return remote_url.resolve().as_uri()
    if not isinstance(remote_url, str) or not remote_url.strip():
        raise GitHubURLError("remote_url must be a non-empty string or Path")
    candidate = remote_url.strip()
    if problem := sources.url_problem(candidate):
        # Allow local fixture directories passed cleanly as paths by converting to file:// URI.
        p = Path(candidate)
        if not candidate.startswith("-") and p.exists():
            return p.resolve().as_uri()
        raise GitHubURLError(problem)
    return candidate


def list_remote_refs(remote: str, *, timeout: int = 30) -> set[str]:
    """Return branch and tag short names advertised by ``remote``."""
    try:
        r = _safe_git(["ls-remote", "--heads", "--tags", "--", remote], timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise GitHubFetchError(f"timed out listing refs from {remote}") from e
    if r.returncode != 0:
        raise GitHubFetchError(f"failed to list remote refs: {sources._last_line(r, 'ls-remote')}")
    names: set[str] = set()
    for line in r.stdout.splitlines():
        if "\t" not in line:
            continue
        _, refname = line.split("\t", 1)
        if refname.endswith("^{}"):
            continue
        if refname.startswith("refs/heads/"):
            names.add(refname[len("refs/heads/"):])
        elif refname.startswith("refs/tags/"):
            names.add(refname[len("refs/tags/"):])
    return names


def resolve_target(
    target: GitHubTarget,
    *,
    remote_refs: set[str] | None = None,
    remote_url: str | Path | None = None,
    timeout: int = 30,
) -> GitHubTarget:
    """Resolve ``tree`` / ``blob`` ref vs path ambiguity (including slash branch names) against remote refs."""
    if target.kind not in ("tree", "blob") or not target.raw_segments:
        return target

    segs = target.raw_segments
    refs = remote_refs if remote_refs is not None else list_remote_refs(_resolve_remote(target, remote_url), timeout=timeout)

    max_k = len(segs) - 1 if target.kind == "blob" else len(segs)
    for k in range(max_k, 0, -1):
        try:
            candidate = _validate_ref("/".join(segs[:k]))
        except GitHubURLError:
            continue
        if candidate in refs:
            subpath = _validate_subpath(segs[k:])
            return GitHubTarget(
                url=target.url,
                kind=target.kind,
                owner=target.owner,
                repo=target.repo,
                refs=(candidate,),
                path=subpath,
                pull_number=target.pull_number,
                raw_segments=segs,
            )

    if _HEX_SHA.match(segs[0]) and (target.kind != "blob" or len(segs) >= 2):
        subpath = _validate_subpath(segs[1:])
        return GitHubTarget(
            url=target.url,
            kind=target.kind,
            owner=target.owner,
            repo=target.repo,
            refs=(segs[0],),
            path=subpath,
            pull_number=target.pull_number,
            raw_segments=segs,
        )

    raise GitHubFetchError(f"could not resolve ref for {target.kind} link: {target.url}")


def _rev_parse(repo: Path, rev: str, deadline: float) -> str:
    if rev.startswith("-"):
        raise GitHubFetchError(f"invalid revision: {rev!r}")
    r = _safe_git(["rev-parse", "--verify", f"{rev}^{{commit}}"], cwd=repo, timeout=_remaining(deadline))
    if r.returncode != 0:
        raise GitHubFetchError(f"could not resolve commit {rev!r}: {sources._last_line(r, 'rev-parse')}")
    return r.stdout.strip()


def _merge_base(repo: Path, a: str, b: str, deadline: float) -> str | None:
    r = _safe_git(["merge-base", a, b], cwd=repo, timeout=_remaining(deadline))
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def _fetch_into(
    repo: Path,
    refspecs: list[str],
    *,
    depth: int | None,
    deadline: float,
    max_bytes: int,
) -> None:
    args = ["fetch", "--no-tags", *(["--depth", str(depth)] if depth is not None else []), "origin", "--", *refspecs]
    r = _safe_git(
        args,
        cwd=repo,
        timeout=_remaining(deadline),
        deadline=deadline,
        watch_dir=repo,
        max_bytes=max_bytes,
    )
    if r.returncode != 0:
        raise GitHubFetchError(f"git fetch failed: {sources._last_line(r, 'fetch')}")
    _enforce_size(repo, max_bytes, deadline=deadline)


def _resolve_commit_prefix(repo: Path, prefix: str, deadline: float) -> str:
    r = _safe_git(["rev-parse", f"--disambiguate={prefix}"], cwd=repo, timeout=_remaining(deadline))
    if r.returncode != 0:
        raise GitHubFetchError(f"could not resolve commit {prefix!r}: {sources._last_line(r, 'rev-parse')}")
    commits: list[str] = []
    for line in r.stdout.splitlines():
        oid = line.strip()
        if not oid:
            continue
        t = _safe_git(["cat-file", "-t", oid], cwd=repo, timeout=_remaining(deadline))
        if t.returncode == 0 and t.stdout.strip() == "commit":
            commits.append(oid)
    if not commits:
        raise GitHubFetchError(f"could not resolve commit {prefix!r}: not found")
    if len(commits) > 1:
        raise GitHubFetchError(f"ambiguous commit SHA {prefix!r}")
    return commits[0]


def _fetch_ref_or_oid(
    repo: Path,
    spec: str,
    *,
    depth: int | None,
    deadline: float,
    max_bytes: int,
    commit_only: bool = False,
) -> str:
    """Fetch a ref name or full/abbreviated commit SHA into ``repo`` and return its full commit OID."""
    try:
        _fetch_into(repo, [spec], depth=depth, deadline=deadline, max_bytes=max_bytes)
        if commit_only:
            return _resolve_commit_prefix(repo, spec, deadline)
        return _rev_parse(repo, "FETCH_HEAD", deadline)
    except _SizeLimitError:
        raise
    except GitHubFetchError:
        if not _HEX_SHA.match(spec):
            raise

    # Short SHAs (and raw unadvertised SHAs on strict remotes) need advertised history fetched locally.
    _fetch_into(repo, ["HEAD"], depth=None, deadline=deadline, max_bytes=max_bytes)
    try:
        return _resolve_commit_prefix(repo, spec, deadline) if commit_only else _rev_parse(repo, spec, deadline)
    except GitHubFetchError:
        _fetch_into(
            repo,
            ["refs/heads/*:refs/remotes/origin/*", "refs/tags/*:refs/tags/*"],
            depth=None,
            deadline=deadline,
            max_bytes=max_bytes,
        )
        return _resolve_commit_prefix(repo, spec, deadline) if commit_only else _rev_parse(repo, spec, deadline)


def _init_staging(tmp: Path, remote: str, deadline: float) -> None:
    r1 = _safe_git(["init", "-q", str(tmp)], timeout=_remaining(deadline))
    if r1.returncode != 0:
        raise GitHubFetchError(f"git init failed: {sources._last_line(r1, 'init')}")
    r2 = _safe_git(["remote", "add", "origin", "--", remote], cwd=tmp, timeout=_remaining(deadline))
    if r2.returncode != 0:
        raise GitHubFetchError(f"git remote add failed: {sources._last_line(r2, 'remote')}")


def _checkout_oid(repo: Path, oid: str, deadline: float, max_bytes: int) -> int:
    r = _safe_git(
        ["checkout", "--detach", "--force", oid],
        cwd=repo,
        timeout=_remaining(deadline),
        deadline=deadline,
        watch_dir=repo,
        max_bytes=max_bytes,
    )
    if r.returncode != 0:
        raise GitHubFetchError(f"git checkout failed: {sources._last_line(r, 'checkout')}")
    return _enforce_size(repo, max_bytes, deadline=deadline)


def _is_ancestor(repo: Path, ancestor: str, descendant: str, deadline: float) -> bool:
    r = _safe_git(["merge-base", "--is-ancestor", ancestor, descendant], cwd=repo, timeout=_remaining(deadline))
    return r.returncode == 0


def _has_unverified_shallow_boundary(
    repo: Path,
    base_oid: str,
    head_oid: str,
    mb: str | None,
    deadline: float,
) -> bool:
    shallow_file = repo / ".git" / "shallow"
    if not shallow_file.exists():
        return False
    try:
        boundaries = [line.strip() for line in shallow_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return True
    for graft in boundaries:
        # A shallow boundary already behind `mb` cannot hide a newer common ancestor above `mb`.
        if mb is not None and _is_ancestor(repo, graft, mb, deadline):
            continue
        if _is_ancestor(repo, graft, base_oid, deadline) or _is_ancestor(repo, graft, head_oid, deadline):
            return True
    return False


def _deepen_until_merge_base(
    repo: Path,
    base_oid: str,
    head_oid: str,
    deepen_specs: list[str],
    *,
    deadline: float,
    max_bytes: int,
) -> str:
    mb = _merge_base(repo, base_oid, head_oid, deadline)
    if mb is not None and not _has_unverified_shallow_boundary(repo, base_oid, head_oid, mb, deadline):
        return mb

    for _ in range(_MAX_DEEPEN_STEPS):
        # Shallow clones of long-lived branches may hide a newer common ancestor behind a shallow graft.
        r = _safe_git(
            ["fetch", "--no-tags", "--deepen", str(_FETCH_DEPTH_STEP), "origin", "--", *deepen_specs],
            cwd=repo,
            timeout=_remaining(deadline),
            deadline=deadline,
            watch_dir=repo,
            max_bytes=max_bytes,
        )
        if r.returncode != 0:
            break
        _enforce_size(repo, max_bytes, deadline=deadline)
        mb = _merge_base(repo, base_oid, head_oid, deadline)
        if mb is not None and not _has_unverified_shallow_boundary(repo, base_oid, head_oid, mb, deadline):
            return mb

    # Final fallback within size & timeout limits when history exceeds the shallow-step cap.
    r = _safe_git(
        ["fetch", "--no-tags", "--unshallow", "origin", "--", *deepen_specs],
        cwd=repo,
        timeout=_remaining(deadline),
        deadline=deadline,
        watch_dir=repo,
        max_bytes=max_bytes,
    )
    if r.returncode == 0:
        _enforce_size(repo, max_bytes, deadline=deadline)
        mb = _merge_base(repo, base_oid, head_oid, deadline)
        if mb is not None and not _has_unverified_shallow_boundary(repo, base_oid, head_oid, mb, deadline):
            return mb

    raise GitHubFetchError(f"could not find merge base between {base_oid[:12]} and {head_oid[:12]}")


def _fetch_compare_merge_base(
    repo: Path,
    base_spec: str,
    head_spec: str,
    *,
    deadline: float,
    max_bytes: int,
) -> tuple[str, str]:
    head_oid = _fetch_ref_or_oid(repo, head_spec, depth=_FETCH_DEPTH_STEP, deadline=deadline, max_bytes=max_bytes)
    base_tip = _fetch_ref_or_oid(repo, base_spec, depth=_FETCH_DEPTH_STEP, deadline=deadline, max_bytes=max_bytes)
    deepen_specs: list[str] = []
    if not _HEX_SHA.match(head_spec):
        deepen_specs.append(head_spec)
    if not _HEX_SHA.match(base_spec):
        deepen_specs.append(base_spec)
    if not deepen_specs:
        deepen_specs = ["refs/heads/*:refs/remotes/origin/*"]
    mb = _deepen_until_merge_base(repo, base_tip, head_oid, deepen_specs, deadline=deadline, max_bytes=max_bytes)
    return head_oid, mb


def _fetch_pull_merge_base(
    repo: Path,
    pr_num: int,
    head_spec: str,
    base_ref: str | None,
    *,
    deadline: float,
    max_bytes: int,
) -> tuple[str, str]:
    if base_ref is not None:
        return _fetch_compare_merge_base(repo, base_ref, head_spec, deadline=deadline, max_bytes=max_bytes)

    merge_spec = f"refs/pull/{pr_num}/merge"
    try:
        # First parent of GitHub's synthetic test-merge ref records the PR's actual target branch commit.
        _fetch_into(repo, [merge_spec], depth=2, deadline=deadline, max_bytes=max_bytes)
        base_parent = _rev_parse(repo, "FETCH_HEAD^1", deadline)
    except _SizeLimitError:
        raise
    except GitHubFetchError as e:
        raise GitHubFetchError(
            f"cannot determine PR #{pr_num} base branch without {merge_spec}; pass base_ref explicitly"
        ) from e

    _fetch_into(repo, [head_spec], depth=_FETCH_DEPTH_STEP, deadline=deadline, max_bytes=max_bytes)
    head_oid = _rev_parse(repo, "FETCH_HEAD", deadline)
    mb = _deepen_until_merge_base(
        repo,
        base_parent,
        head_oid,
        [merge_spec, head_spec],
        deadline=deadline,
        max_bytes=max_bytes,
    )
    return head_oid, mb


def _publish_checkout(tmp: Path, dest: Path, deadline: float) -> None:
    lock = _dest_lock(dest)
    wait_s = deadline - time.monotonic()
    if wait_s <= 0 or not lock.acquire(timeout=wait_s):
        raise GitHubFetchError("operation timed out")
    try:
        _remaining(deadline)
        if dest.exists():
            sources._rmtree(dest)
        tmp.replace(dest)
    finally:
        lock.release()


def fetch_github_target(
    url_or_target: str | GitHubTarget,
    cache_dir: Path,
    *,
    remote_url: str | Path | None = None,
    base_ref: str | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> FetchedRepo:
    """Safely fetch a GitHub link into the single-slot cache ``cache_dir/<owner>/<repo>``.

    Replaces any prior checkout in ``cache_dir/<owner>/<repo>`` once the new checkout succeeds; callers
    requiring concurrent or independent checkouts for multiple refs should pass distinct ``cache_dir`` roots.
    ``max_bytes`` is monitored continuously while Git runs (terminating the process tree immediately on overflow)
    rather than enforced via an OS filesystem quota.
    """
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")

    target = parse_github_url(url_or_target) if isinstance(url_or_target, str) else url_or_target
    _validate_owner_repo(target.owner, target.repo)
    if base_ref is not None:
        _validate_ref(base_ref, label="base_ref")
    remote = _resolve_remote(target, remote_url)
    deadline = time.monotonic() + timeout

    try:
        resolved = resolve_target(target, remote_url=remote_url, timeout=_remaining(deadline))
        _validate_owner_repo(resolved.owner, resolved.repo)
        root = Path(cache_dir).resolve()
        dest = (root / resolved.owner / resolved.repo).resolve()
        if dest.parent.parent != root or not dest.is_relative_to(root):
            raise GitHubURLError("resolved cache path escapes cache_dir")

        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=f".{dest.name}.", dir=dest.parent))

        try:
            _init_staging(tmp, remote, deadline)
            base_sha: str | None = None

            if resolved.kind in ("repo", "tree", "blob"):
                spec = resolved.refs[0] if resolved.refs else "HEAD"
                head_sha = _fetch_ref_or_oid(tmp, spec, depth=1, deadline=deadline, max_bytes=max_bytes)
                size_bytes = _checkout_oid(tmp, head_sha, deadline, max_bytes)
            elif resolved.kind == "commit":
                head_sha = _fetch_ref_or_oid(
                    tmp, resolved.refs[0], depth=1, deadline=deadline, max_bytes=max_bytes, commit_only=True
                )
                size_bytes = _checkout_oid(tmp, head_sha, deadline, max_bytes)
            elif resolved.kind == "pull":
                if resolved.pull_number is None:
                    raise GitHubURLError("pull target is missing pull_number")
                head_sha, base_sha = _fetch_pull_merge_base(
                    tmp, resolved.pull_number, resolved.refs[0], base_ref, deadline=deadline, max_bytes=max_bytes
                )
                size_bytes = _checkout_oid(tmp, head_sha, deadline, max_bytes)
            elif resolved.kind == "compare":
                if len(resolved.refs) == 2:
                    base_spec, head_spec = resolved.refs
                else:
                    base_spec, head_spec = base_ref or "HEAD", resolved.refs[0]
                head_sha, base_sha = _fetch_compare_merge_base(
                    tmp, base_spec, head_spec, deadline=deadline, max_bytes=max_bytes
                )
                size_bytes = _checkout_oid(tmp, head_sha, deadline, max_bytes)
            else:  # pragma: no cover - Literal guarantees all kinds are handled
                raise GitHubURLError(f"unsupported link kind: {resolved.kind}")

            if resolved.path is not None:
                tmp_root = tmp.resolve()
                sub = (tmp / resolved.path).resolve()
                if not sub.is_relative_to(tmp_root):
                    raise GitHubURLError("target path escapes repository root")
                if not sub.exists():
                    raise GitHubFetchError(f"path not found in checkout: {resolved.path}")
                if resolved.kind == "blob" and not sub.is_file():
                    raise GitHubFetchError(f"blob path is not a file: {resolved.path}")
                if resolved.kind == "tree" and not sub.is_dir():
                    raise GitHubFetchError(f"tree path is not a directory: {resolved.path}")

            _publish_checkout(tmp, dest, deadline)
            return FetchedRepo(
                target=resolved,
                path=dest,
                head_sha=head_sha,
                base_sha=base_sha,
                size_bytes=size_bytes,
            )
        finally:
            if tmp.exists():
                sources._rmtree(tmp, ignore_errors=True)
    except subprocess.TimeoutExpired as e:
        raise GitHubFetchError(f"git timed out after {timeout}s") from e
