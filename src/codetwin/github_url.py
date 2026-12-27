"""Parse GitHub links safely into typed targets and fetch them into a local cache (#142).

Supports repository, ``tree``, ``blob``, ``pull/<n>``, ``commit``, and ``compare`` links under
``https://github.com/...``. Reuses the hardened git invocation and cleanup helpers from
``codetwin.crossrepo.sources`` so hooks, external transports, and arbitrary code execution stay disabled
while enforcing size and timeout limits.
"""
from __future__ import annotations

import contextlib
import os
import re
import subprocess
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlsplit

from codetwin.crossrepo import sources

TargetKind = Literal["repo", "tree", "blob", "pull", "commit", "compare"]

DEFAULT_TIMEOUT = 120
DEFAULT_MAX_BYTES = 500 * 1024 * 1024  # 500 MiB
_FETCH_DEPTH_STEP = 50
_MAX_DEEPEN_STEPS = 10

_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO = re.compile(r"^[A-Za-z0-9._-]+$")
_HEX_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
_CONTROL_OR_SPACE = re.compile(r"[\s\x00-\x1f\x7f]")


class GitHubURLError(ValueError):
    """Raised when a pasted URL is invalid, unsafe, or not a supported GitHub link."""


class GitHubFetchError(RuntimeError):
    """Raised when fetching a GitHub target fails, times out, or exceeds the size limit."""


class _SizeLimitError(GitHubFetchError):
    """Internal subclass so size-limit failures abort immediately without fallback fetches."""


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

    @property
    def clone_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}.git"


@dataclass(frozen=True)
class FetchedRepo:
    """Local cached checkout for a fetched GitHub target."""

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
        if not seg or seg in (".", "..") or "\\" in seg or _CONTROL_OR_SPACE.search(seg):
            raise GitHubURLError(f"invalid repository path segment: {seg!r}")
    return "/".join(segs)


def _split_compare(spec: str) -> tuple[str, ...]:
    if not spec:
        raise GitHubURLError("compare link is missing refs")
    if "..." in spec:
        left, sep, right = spec.partition("...")
        if "..." in right:
            raise GitHubURLError(f"invalid compare specification: {spec!r}")
        return (_validate_ref(left, label="base ref"), _validate_ref(right, label="head ref"))
    if ".." in spec:
        left, sep, right = spec.partition("..")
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
        if seg in (".", "..") or "/" in seg or "\\" in seg or _CONTROL_OR_SPACE.search(seg):
            raise GitHubURLError(f"invalid path segment in URL: {seg!r}")
    if len(raw_segs) < 2:
        raise GitHubURLError("URL must include both owner and repository name")

    owner = raw_segs[0]
    repo = raw_segs[1]
    if len(raw_segs) == 2 and repo.endswith(".git"):
        repo = repo[:-4]
    if not _OWNER.match(owner):
        raise GitHubURLError(f"invalid GitHub owner: {owner!r}")
    if not repo or repo in (".", "..") or not _REPO.match(repo):
        raise GitHubURLError(f"invalid GitHub repository name: {repo!r}")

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


def _safe_git(args: list[str], cwd: Path | None = None, timeout: int = DEFAULT_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run git with hooks, ext:: transport, fsmonitor, submodules, and inherited GIT_* disabled."""
    return sources._git(
        ["-c", "core.fsmonitor=false", "-c", "submodule.recurse=false", *args],
        cwd=cwd,
        timeout=max(1, int(timeout)),
    )


def _remaining(deadline: float) -> int:
    left = deadline - time.monotonic()
    if left <= 0:
        raise GitHubFetchError("operation timed out")
    return max(1, int(left) + (1 if left % 1 > 0 else 0))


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
        candidate = _validate_ref("/".join(segs[:k]))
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


def _dir_bytes(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        root_p = Path(root)
        for name in files:
            with contextlib.suppress(OSError):
                total += (root_p / name).stat(follow_symlinks=False).st_size
    return total


def _enforce_size(path: Path, max_bytes: int) -> int:
    size = _dir_bytes(path)
    if size > max_bytes:
        raise _SizeLimitError(f"repository exceeds size limit ({size} > {max_bytes} bytes)")
    return size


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
    r = _safe_git(args, cwd=repo, timeout=_remaining(deadline))
    if r.returncode != 0:
        raise GitHubFetchError(f"git fetch failed: {sources._last_line(r, 'fetch')}")
    _enforce_size(repo, max_bytes)


def _init_staging(tmp: Path, remote: str, deadline: float) -> None:
    r1 = _safe_git(["init", "-q", str(tmp)], timeout=_remaining(deadline))
    if r1.returncode != 0:
        raise GitHubFetchError(f"git init failed: {sources._last_line(r1, 'init')}")
    r2 = _safe_git(["remote", "add", "origin", "--", remote], cwd=tmp, timeout=_remaining(deadline))
    if r2.returncode != 0:
        raise GitHubFetchError(f"git remote add failed: {sources._last_line(r2, 'remote')}")


def _checkout_oid(repo: Path, oid: str, deadline: float, max_bytes: int) -> int:
    r = _safe_git(["checkout", "--detach", "--force", oid], cwd=repo, timeout=_remaining(deadline))
    if r.returncode != 0:
        raise GitHubFetchError(f"git checkout failed: {sources._last_line(r, 'checkout')}")
    return _enforce_size(repo, max_bytes)


def _fetch_and_find_merge_base(
    repo: Path,
    base_spec: str,
    head_spec: str,
    *,
    deadline: float,
    max_bytes: int,
) -> tuple[str, str]:
    _fetch_into(repo, [head_spec], depth=_FETCH_DEPTH_STEP, deadline=deadline, max_bytes=max_bytes)
    head_oid = _rev_parse(repo, "FETCH_HEAD", deadline)
    _fetch_into(repo, [base_spec], depth=_FETCH_DEPTH_STEP, deadline=deadline, max_bytes=max_bytes)
    base_tip = _rev_parse(repo, "FETCH_HEAD", deadline)

    mb = _merge_base(repo, base_tip, head_oid, deadline)
    if mb is not None:
        return head_oid, mb

    for _ in range(_MAX_DEEPEN_STEPS):
        # Shallow clones of long-lived branches may need extra history to uncover the common ancestor.
        r = _safe_git(
            ["fetch", "--no-tags", "--deepen", str(_FETCH_DEPTH_STEP), "origin", "--", head_spec, base_spec],
            cwd=repo,
            timeout=_remaining(deadline),
        )
        if r.returncode != 0:
            break
        _enforce_size(repo, max_bytes)
        mb = _merge_base(repo, base_tip, head_oid, deadline)
        if mb is not None:
            return head_oid, mb

    # Final fallback within size & timeout limits when the remote repo is shallow-unfriendly or deeper.
    r = _safe_git(["fetch", "--no-tags", "--unshallow", "origin", "--", head_spec, base_spec], cwd=repo, timeout=_remaining(deadline))
    if r.returncode == 0:
        _enforce_size(repo, max_bytes)
        mb = _merge_base(repo, base_tip, head_oid, deadline)
        if mb is not None:
            return head_oid, mb

    raise GitHubFetchError(f"could not find merge base between {base_spec!r} and {head_spec!r}")


def fetch_github_target(
    url_or_target: str | GitHubTarget,
    cache_dir: Path,
    *,
    remote_url: str | Path | None = None,
    base_ref: str | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> FetchedRepo:
    """Safely fetch a GitHub link into ``cache_dir/<owner>/<repo>`` without running repo hooks or code."""
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")

    target = parse_github_url(url_or_target) if isinstance(url_or_target, str) else url_or_target
    if base_ref is not None:
        _validate_ref(base_ref, label="base_ref")
    remote = _resolve_remote(target, remote_url)
    deadline = time.monotonic() + timeout

    try:
        resolved = resolve_target(target, remote_url=remote_url, timeout=_remaining(deadline))
        root = Path(cache_dir).resolve()
        dest = (root / resolved.owner / resolved.repo).resolve()
        if not dest.is_relative_to(root):
            raise GitHubURLError("resolved cache path escapes cache_dir")

        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.partial")
        if tmp.exists():
            sources._rmtree(tmp)

        try:
            _init_staging(tmp, remote, deadline)
            base_sha: str | None = None

            if resolved.kind in ("repo", "tree", "blob"):
                spec = resolved.refs[0] if resolved.refs else "HEAD"
                _fetch_into(tmp, [spec], depth=1, deadline=deadline, max_bytes=max_bytes)
                head_sha = _rev_parse(tmp, "FETCH_HEAD", deadline)
                size_bytes = _checkout_oid(tmp, head_sha, deadline, max_bytes)
            elif resolved.kind == "commit":
                sha = resolved.refs[0]
                try:
                    _fetch_into(tmp, [sha], depth=1, deadline=deadline, max_bytes=max_bytes)
                    head_sha = _rev_parse(tmp, sha, deadline)
                except _SizeLimitError:
                    raise
                except GitHubFetchError:
                    # Some git remotes only allow fetching advertised refs rather than raw SHAs.
                    _fetch_into(tmp, ["HEAD"], depth=None, deadline=deadline, max_bytes=max_bytes)
                    try:
                        head_sha = _rev_parse(tmp, sha, deadline)
                    except GitHubFetchError:
                        _fetch_into(
                            tmp,
                            ["refs/heads/*:refs/remotes/origin/*", "refs/tags/*:refs/tags/*"],
                            depth=None,
                            deadline=deadline,
                            max_bytes=max_bytes,
                        )
                        head_sha = _rev_parse(tmp, sha, deadline)
                size_bytes = _checkout_oid(tmp, head_sha, deadline, max_bytes)
            elif resolved.kind == "pull":
                head_spec = resolved.refs[0]
                base_spec = base_ref or "HEAD"
                head_sha, base_sha = _fetch_and_find_merge_base(
                    tmp, base_spec, head_spec, deadline=deadline, max_bytes=max_bytes
                )
                size_bytes = _checkout_oid(tmp, head_sha, deadline, max_bytes)
            elif resolved.kind == "compare":
                if len(resolved.refs) == 2:
                    base_spec, head_spec = resolved.refs
                else:
                    base_spec, head_spec = base_ref or "HEAD", resolved.refs[0]
                head_sha, base_sha = _fetch_and_find_merge_base(
                    tmp, base_spec, head_spec, deadline=deadline, max_bytes=max_bytes
                )
                size_bytes = _checkout_oid(tmp, head_sha, deadline, max_bytes)
            else:  # pragma: no cover - Literal guarantees all kinds are handled
                raise GitHubURLError(f"unsupported link kind: {resolved.kind}")

            if resolved.path is not None:
                sub = (tmp / resolved.path).resolve()
                if not sub.is_relative_to(tmp.resolve()):
                    raise GitHubURLError("target path escapes repository root")

            if dest.exists():
                sources._rmtree(dest)
            tmp.replace(dest)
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
