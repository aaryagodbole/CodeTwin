"""Tests for safe GitHub link parsing, ref resolution, and local-fixture fetching (#142)."""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from codetwin import github_url
from codetwin.crossrepo import sources
from codetwin.github_url import (
    GitHubFetchError,
    GitHubTarget,
    GitHubURLError,
    fetch_github_target,
    list_remote_refs,
    parse_github_url,
    resolve_target,
)


def _git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in sources._GIT_LOCATION}
    r = subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return r.stdout.strip()


def _make_upstream_repo(tmp_path: Path) -> dict[str, object]:
    """Build a fixture repo with main, release, slash branch, tag, spaces/bracket paths, fork PRs, and merge ref."""
    bare = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", "-b", "main", str(bare))

    work = tmp_path / "work"
    _git(tmp_path, "clone", "-q", bare.as_uri(), str(work))
    _git(work, "checkout", "-q", "-B", "main")
    (work / "README.md").write_text("# demo\n")
    (work / "src").mkdir()
    (work / "src" / "app.py").write_text("def greet():\n    return 'v1'\n")
    (work / "docs").mkdir()
    (work / "docs" / "User Guide.md").write_text("# Guide\n")
    (work / "src" / "[id]").mkdir()
    (work / "src" / "[id]" / "page.py").write_text("PAGE = 1\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "init")
    c0 = _git(work, "rev-parse", "HEAD")

    # Release branch stays at c0.
    _git(work, "checkout", "-q", "-b", "release", c0)
    _git(work, "checkout", "-q", "main")

    (work / "src" / "app.py").write_text("def greet():\n    return 'v2'\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "base-point")
    c1 = _git(work, "rev-parse", "HEAD")

    # Branch off c1 with a slash name ("feat/slash") and tag ("v1.0").
    _git(work, "checkout", "-q", "-b", "feat/slash")
    (work / "src" / "slash.py").write_text("VAL = 1\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "slash-branch-work")
    slash_sha = _git(work, "rev-parse", "HEAD")
    _git(work, "tag", "v1.0", c0)

    # Advance main past c1 so c1 is strictly behind main tip (tests real merge-base calculation).
    _git(work, "checkout", "-q", "main")
    (work / "main_only.txt").write_text("main moved\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "main-advance")
    c2 = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-q", "origin", "main", "release", "feat/slash", "--tags")

    # PR #7: fork PR branching off main@c1 (no refs/pull/7/merge -> requires explicit base_ref).
    fork = tmp_path / "fork"
    _git(tmp_path, "clone", "-q", bare.as_uri(), str(fork))
    _git(fork, "checkout", "-q", "-b", "fork-fix", c1)
    (fork / "src" / "app.py").write_text("def greet():\n    return 'fork-pr'\n")
    _git(fork, "add", "-A")
    _git(fork, "commit", "-qm", "fork commit 1")
    (fork / "fork_note.txt").write_text("from fork\n")
    _git(fork, "add", "-A")
    _git(fork, "commit", "-qm", "fork commit 2")
    pr_head = _git(fork, "rev-parse", "HEAD")
    _git(fork, "push", "-q", bare.as_uri(), f"{pr_head}:refs/pull/7/head")

    # PR #8: fork PR targeting non-default branch `release` (at c0) WITH synthetic refs/pull/8/merge.
    _git(fork, "checkout", "-q", "-b", "fork-release", c0)
    (fork / "release_fix.txt").write_text("fix on release\n")
    _git(fork, "add", "-A")
    _git(fork, "commit", "-qm", "release fork commit")
    pr8_head = _git(fork, "rev-parse", "HEAD")
    _git(fork, "push", "-q", bare.as_uri(), f"{pr8_head}:refs/pull/8/head")
    _git(work, "checkout", "-q", "release")
    _git(work, "fetch", "-q", bare.as_uri(), f"{pr8_head}:refs/heads/_tmp_pr8")
    _git(work, "merge", "--no-ff", "-qm", "Merge PR #8 into release", "_tmp_pr8")
    pr8_merge = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-q", bare.as_uri(), f"{pr8_merge}:refs/pull/8/merge")

    return {
        "remote": bare,
        "c0": c0,
        "c1": c1,
        "c2": c2,
        "slash_sha": slash_sha,
        "pr_head": pr_head,
        "pr8_head": pr8_head,
    }


def test_parse_all_supported_link_kinds() -> None:
    t_repo = parse_github_url("https://github.com/acme/widget/")
    assert (t_repo.kind, t_repo.owner, t_repo.repo, t_repo.refs, t_repo.path) == ("repo", "acme", "widget", (), None)
    assert t_repo.clone_url == "https://github.com/acme/widget.git"

    t_git = parse_github_url("https://github.com/acme/widget.git")
    assert t_git.kind == "repo" and t_git.repo == "widget"

    t_tree = parse_github_url("https://github.com/acme/widget/tree/main/src/pkg")
    assert (t_tree.kind, t_tree.refs, t_tree.path) == ("tree", ("main",), "src/pkg")

    t_blob = parse_github_url("https://github.com/acme/widget/blob/v1.0/src/app.py#L10-L20")
    assert (t_blob.kind, t_blob.refs, t_blob.path) == ("blob", ("v1.0",), "src/app.py")

    t_spaces = parse_github_url("https://github.com/acme/widget/blob/main/docs/User%20Guide.md")
    assert (t_spaces.kind, t_spaces.refs, t_spaces.path) == ("blob", ("main",), "docs/User Guide.md")

    t_pull = parse_github_url("https://github.com/acme/widget/pull/42/files")
    assert (t_pull.kind, t_pull.pull_number, t_pull.refs) == ("pull", 42, ("refs/pull/42/head",))

    t_commit = parse_github_url("https://github.com/acme/widget/commit/deadbeef1234")
    assert (t_commit.kind, t_commit.refs) == ("commit", ("deadbeef1234",))

    t_cmp = parse_github_url("https://github.com/acme/widget/compare/release/1.0...feat/new")
    assert (t_cmp.kind, t_cmp.refs) == ("compare", ("release/1.0", "feat/new"))

    t_cmp2 = parse_github_url("https://github.com/acme/widget/compare/v1..v2")
    assert (t_cmp2.kind, t_cmp2.refs) == ("compare", ("v1", "v2"))

    t_cmp1 = parse_github_url("https://github.com/acme/widget/compare/feat/solo")
    assert (t_cmp1.kind, t_cmp1.refs) == ("compare", ("feat/solo",))


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "-https://github.com/acme/widget",
        "https://github.com/acme/widget\n",
        "https://github.com/acme/widget\\sub",
        "http://github.com/acme/widget",
        "ssh://git@github.com/acme/widget.git",
        "git://github.com/acme/widget.git",
        "file:///tmp/widget",
        "ext::sh -c id",
        "git@github.com:acme/widget.git",
        "https://user@github.com/acme/widget",
        "https://token:x-oauth-basic@github.com/acme/widget",
        "https://github.com:8443/acme/widget",
        "https://gitlab.com/acme/widget",
        "https://evilgithub.com/acme/widget",
        "https://raw.githubusercontent.com/acme/widget/main/a.py",
        "https://github.com/acme",
        "https://github.com/../etc/passwd",
        "https://github.com/acme/widget/blob/main/%2e%2e/secret",
        "https://github.com/acme/widget/blob/main/.git/config",
        "https://github.com/acme/widget/tree",
        "https://github.com/acme/widget/blob/main",
        "https://github.com/acme/widget/pull/0",
        "https://github.com/acme/widget/pull/abc",
        "https://github.com/acme/widget/pull/1/unknown",
        "https://github.com/acme/widget/commit/not-hex",
        "https://github.com/acme/widget/compare",
        "https://github.com/acme/widget/compare/a...b...c",
        "https://github.com/acme/widget/compare/a..b..c",
        "https://github.com:notaport/acme/widget",
        "https://github.com/-badowner/widget",
        "https://github.com/acme/.git",
        "https://github.com/acme/widget/issues/1",
        "https://github.com/acme/widget/tree/-branch/src",
    ],
)
def test_parse_rejects_unsafe_and_invalid_urls(bad_url: str) -> None:
    with pytest.raises(GitHubURLError):
        parse_github_url(bad_url)


def test_direct_target_rejects_unsafe_owner_or_repo_and_preserves_cache_root(tmp_path: Path) -> None:
    """Directly constructed targets cannot escape or delete the cache root (#142)."""
    with pytest.raises(GitHubURLError):
        GitHubTarget(url="https://github.com/acme/..", kind="repo", owner="acme", repo="..")
    with pytest.raises(GitHubURLError):
        GitHubTarget(url="https://github.com/../app", kind="repo", owner="..", repo="app")
    with pytest.raises(GitHubURLError):
        GitHubTarget(url="https://github.com/acme/.git", kind="repo", owner="acme", repo=".git")

    # Even if __post_init__ is bypassed, fetch_github_target validates before resolving dest.
    cache = tmp_path / "cache"
    sentinel = cache / "other" / "keep.txt"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("keep")

    forged = object.__new__(GitHubTarget)
    object.__setattr__(forged, "url", "https://github.com/acme/..")
    object.__setattr__(forged, "kind", "repo")
    object.__setattr__(forged, "owner", "acme")
    object.__setattr__(forged, "repo", "..")
    object.__setattr__(forged, "refs", ())
    object.__setattr__(forged, "path", None)
    object.__setattr__(forged, "pull_number", None)
    object.__setattr__(forged, "raw_segments", ())

    with pytest.raises(GitHubURLError):
        fetch_github_target(forged, cache, remote_url=tmp_path)
    assert sentinel.read_text() == "keep"


def test_resolve_target_splits_slash_branches_invalid_candidates_and_shas() -> None:
    refs = {"main", "feat/slash", "release/v1/rc1"}

    tree_target = parse_github_url("https://github.com/acme/app/tree/feat/slash/src/sub")
    resolved_tree = resolve_target(tree_target, remote_refs=refs)
    assert resolved_tree.refs == ("feat/slash",)
    assert resolved_tree.path == "src/sub"

    blob_target = parse_github_url("https://github.com/acme/app/blob/release/v1/rc1/README.md")
    resolved_blob = resolve_target(blob_target, remote_refs=refs)
    assert resolved_blob.refs == ("release/v1/rc1",)
    assert resolved_blob.path == "README.md"

    # Candidate prefix `main/src/[id]` is invalid as a git ref, so resolver skips it and matches `main`.
    brackets = parse_github_url("https://github.com/acme/app/blob/main/src/%5Bid%5D/page.py")
    resolved_brackets = resolve_target(brackets, remote_refs=refs)
    assert resolved_brackets.refs == ("main",)
    assert resolved_brackets.path == "src/[id]/page.py"

    branch_root = parse_github_url("https://github.com/acme/app/tree/feat/slash")
    resolved_root = resolve_target(branch_root, remote_refs=refs)
    assert resolved_root.refs == ("feat/slash",)
    assert resolved_root.path is None

    sha_blob = parse_github_url("https://github.com/acme/app/blob/0123456789abcdef/src/app.py")
    resolved_sha = resolve_target(sha_blob, remote_refs=refs)
    assert resolved_sha.refs == ("0123456789abcdef",)
    assert resolved_sha.path == "src/app.py"


def test_fetch_local_fixtures_all_kinds_short_shas_and_pr_base(tmp_path: Path) -> None:
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)
    cache = tmp_path / "cache"

    assert {"main", "release", "feat/slash", "v1.0"}.issubset(list_remote_refs(remote.as_uri()))

    # 1. Repository root
    f_repo = fetch_github_target("https://github.com/acme/app", cache, remote_url=remote)
    assert f_repo.path == (cache / "acme" / "app").resolve()
    assert f_repo.head_sha == fx["c2"]
    assert f_repo.base_sha is None
    assert (f_repo.path / "main_only.txt").is_file()

    # 2. Tree with slash-containing branch + subpath
    f_tree = fetch_github_target("https://github.com/acme/app/tree/feat/slash/src", cache, remote_url=remote)
    assert f_tree.target.refs == ("feat/slash",)
    assert f_tree.target.path == "src"
    assert f_tree.head_sha == fx["slash_sha"]
    assert (f_tree.path / "src" / "slash.py").is_file()

    # 3. Blobs with tag ref, encoded spaces, and bracket path
    f_blob = fetch_github_url_result = fetch_github_target(
        "https://github.com/acme/app/blob/v1.0/src/app.py", cache, remote_url=remote
    )
    assert fetch_github_url_result.head_sha == fx["c0"]
    assert "'v1'" in (f_blob.path / "src" / "app.py").read_text()

    f_space = fetch_github_target(
        "https://github.com/acme/app/blob/main/docs/User%20Guide.md", cache, remote_url=remote
    )
    assert (f_space.path / "docs" / "User Guide.md").is_file()

    f_bracket = fetch_github_target(
        "https://github.com/acme/app/blob/main/src/%5Bid%5D/page.py", cache, remote_url=remote
    )
    assert f_bracket.target.path == "src/[id]/page.py"
    assert (f_bracket.path / "src" / "[id]" / "page.py").is_file()

    # Missing blob/tree path fails rather than returning an invalid checkout.
    with pytest.raises(GitHubFetchError, match="path not found"):
        fetch_github_target("https://github.com/acme/app/blob/main/nope/none.py", cache, remote_url=remote)

    # 4. PR without refs/pull/N/merge requires base_ref explicitly; with base_ref returns fork head + merge base.
    with pytest.raises(GitHubFetchError, match="base_ref"):
        fetch_github_target("https://github.com/acme/app/pull/7", cache, remote_url=remote)

    f_pull7 = fetch_github_target("https://github.com/acme/app/pull/7", cache, remote_url=remote, base_ref="main")
    assert f_pull7.target.pull_number == 7
    assert f_pull7.head_sha == fx["pr_head"]
    assert f_pull7.base_sha == fx["c1"]
    assert (f_pull7.path / "fork_note.txt").read_text().strip() == "from fork"
    assert not (f_pull7.path / "main_only.txt").exists()

    # PR #8 targeting non-default `release` resolves base via refs/pull/8/merge^1 without guessing `main`.
    f_pull8 = fetch_github_target("https://github.com/acme/app/pull/8", cache, remote_url=remote)
    assert f_pull8.head_sha == fx["pr8_head"]
    assert f_pull8.base_sha == fx["c0"]

    # 5. Short 7-char SHAs across commit, tree, blob, and compare
    short_c0 = str(fx["c0"])[:7]
    short_slash = str(fx["slash_sha"])[:7]

    f_commit = fetch_github_target(f"https://github.com/acme/app/commit/{short_c0}", cache, remote_url=remote)
    assert f_commit.head_sha == fx["c0"]

    f_branch_commit = fetch_github_target(
        f"https://github.com/acme/app/commit/{fx['slash_sha']}", cache, remote_url=remote
    )
    assert f_branch_commit.head_sha == fx["slash_sha"]
    assert (f_branch_commit.path / "src" / "slash.py").is_file()

    f_short_tree = fetch_github_target(
        f"https://github.com/acme/app/tree/{short_slash}/src", cache, remote_url=remote
    )
    assert f_short_tree.head_sha == fx["slash_sha"]
    assert (f_short_tree.path / "src" / "slash.py").is_file()

    f_short_blob = fetch_github_target(
        f"https://github.com/acme/app/blob/{short_c0}/src/app.py", cache, remote_url=remote
    )
    assert f_short_blob.head_sha == fx["c0"]

    # 6. Compare (including short SHAs and slash branch vs main)
    f_cmp = fetch_github_target(
        "https://github.com/acme/app/compare/main...feat/slash", cache, remote_url=remote
    )
    assert f_cmp.head_sha == fx["slash_sha"]
    assert f_cmp.base_sha == fx["c1"]

    f_short_cmp = fetch_github_target(
        f"https://github.com/acme/app/compare/{short_c0}...{short_slash}", cache, remote_url=remote
    )
    assert f_short_cmp.head_sha == fx["slash_sha"]
    assert f_short_cmp.base_sha == fx["c0"]


def test_fetch_deepens_shallow_history_to_find_pr_merge_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)

    # Add 5 more commits on main so merge-base c1 is beyond a 2-commit depth step.
    extra = tmp_path / "extra"
    _git(tmp_path, "clone", "-q", remote.as_uri(), str(extra))
    _git(extra, "checkout", "-q", "main")
    for i in range(5):
        (extra / f"m{i}.txt").write_text(f"{i}\n")
        _git(extra, "add", "-A")
        _git(extra, "commit", "-qm", f"m{i}")
    _git(extra, "push", "-q", "origin", "main")

    monkeypatch.setattr(github_url, "_FETCH_DEPTH_STEP", 2)
    fetched = fetch_github_target(
        "https://github.com/acme/app/pull/7", tmp_path / "cache", remote_url=remote, base_ref="main"
    )
    assert fetched.head_sha == fx["pr_head"]
    assert fetched.base_sha == fx["c1"]


def test_concurrent_fetches_do_not_clobber_staging_or_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unique staging dirs and per-destination lock prevent overlapping fetches from failing or leaving leftovers."""
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)
    cache = tmp_path / "cache"

    ready_a = threading.Event()
    release_a = threading.Event()
    real_publish = github_url._publish_checkout
    calls = 0
    calls_lock = threading.Lock()

    def pause_first_publish(tmp: Path, dest: Path, deadline: float) -> None:
        nonlocal calls
        with calls_lock:
            calls += 1
            idx = calls
        if idx == 1:
            ready_a.set()
            assert release_a.wait(timeout=15)
        real_publish(tmp, dest, deadline)

    monkeypatch.setattr(github_url, "_publish_checkout", pause_first_publish)

    results: list[github_url.FetchedRepo] = []
    errors: list[Exception] = []

    def worker(url: str, wait_first: bool) -> None:
        try:
            if wait_first:
                assert ready_a.wait(timeout=15)
            results.append(fetch_github_target(url, cache, remote_url=remote))
        except Exception as e:
            errors.append(e)

    t1 = threading.Thread(target=worker, args=("https://github.com/acme/app/tree/main", False))
    t2 = threading.Thread(target=worker, args=("https://github.com/acme/app/tree/feat/slash", True))
    t1.start()
    t2.start()
    assert ready_a.wait(timeout=15)
    time.sleep(0.05)
    release_a.set()
    t1.join(timeout=30)
    t2.join(timeout=30)

    assert not errors
    assert len(results) == 2
    dest = (cache / "acme" / "app").resolve()
    assert dest.is_dir()
    # No leftover hidden staging directories in parent.
    assert [p.name for p in dest.parent.iterdir()] == ["app"]


def test_fetch_enforces_hooks_off_size_limit_and_timeout_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)
    cache = tmp_path / "cache"

    # Install an executable post-checkout hook via GIT_TEMPLATE_DIR so git WOULD execute it without `-c core.hooksPath=/dev/null`.
    tmpl = tmp_path / "tmpl"
    hooks_dir = tmpl / "hooks"
    hooks_dir.mkdir(parents=True)
    hook_flag = tmp_path / "hook-ran.txt"
    hook = hooks_dir / "post-checkout"
    hook.write_text(f"#!/bin/sh\nprintf ran > '{hook_flag.as_posix()}'\n", encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(tmpl))

    # Prove the template hook fires when `-c core.hooksPath=/dev/null` is omitted.
    probe = tmp_path / "unhardened"
    subprocess.run(["git", "init", "-q", str(probe)], check=True)
    subprocess.run(["git", "fetch", "-q", "--depth", "1", remote.as_uri(), "HEAD"], cwd=probe, check=True)
    subprocess.run(["git", "checkout", "-q", "--detach", "FETCH_HEAD"], cwd=probe, check=True)
    assert hook_flag.exists()
    hook_flag.unlink()

    fetched = fetch_github_target("https://github.com/acme/app", cache, remote_url=remote)
    assert fetched.size_bytes > 0
    assert not hook_flag.exists()

    # In-flight size limit kills git while data is written and leaves no destination or staging dirs.
    big = tmp_path / "big"
    _git(tmp_path, "clone", "-q", remote.as_uri(), str(big))
    _git(big, "checkout", "-q", "main")
    (big / "blob.bin").write_bytes(os.urandom(200_000))
    _git(big, "add", "-A")
    _git(big, "commit", "-qm", "large incompressible payload")
    _git(big, "push", "-q", "origin", "main")

    dest = cache / "acme" / "tiny"
    with pytest.raises(GitHubFetchError, match="size limit"):
        fetch_github_target("https://github.com/acme/tiny", cache, remote_url=remote, max_bytes=32_768)
    assert not dest.exists()
    assert not any(dest.parent.glob(".tiny.*"))

    # Timeout during `fetch` leaves an existing staging directory to exercise `finally` cleanup.
    real_safe_git = github_url._safe_git

    def timeout_on_fetch(args: list[str], cwd: Path | None = None, timeout: int = 120, **kwargs: object):
        if args and args[0] == "fetch":
            raise subprocess.TimeoutExpired(cmd="git", timeout=1)
        return real_safe_git(args, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(github_url, "_safe_git", timeout_on_fetch)
    cache2 = tmp_path / "cache2"
    with pytest.raises(GitHubFetchError, match="timed out"):
        fetch_github_target("https://github.com/acme/app", cache2, remote_url=remote, timeout=5)
    assert not (cache2 / "acme" / "app").exists()
    assert not any((cache2 / "acme").glob(".app.*"))


def test_fetch_error_paths_deadline_walk_and_orphan_compare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)
    cache = tmp_path / "cache"

    # Unresolvable ref raises GitHubFetchError.
    with pytest.raises(GitHubFetchError, match="could not resolve ref"):
        resolve_target(
            parse_github_url("https://github.com/acme/app/tree/no-such-branch/src"),
            remote_refs={"main"},
        )

    # Disconnected orphan history has no merge base.
    orphan = tmp_path / "orphan"
    _git(tmp_path, "clone", "-q", remote.as_uri(), str(orphan))
    _git(orphan, "checkout", "--orphan", "unrelated")
    _git(orphan, "rm", "-rf", ".")
    (orphan / "o.txt").write_text("orphan\n")
    _git(orphan, "add", "-A")
    _git(orphan, "commit", "-qm", "orphan")
    _git(orphan, "push", "-q", "origin", "unrelated")
    with pytest.raises(GitHubFetchError, match="merge base"):
        fetch_github_target("https://github.com/acme/app/compare/main...unrelated", cache, remote_url=remote)

    # Single-ref compare falls back to HEAD as base and overwrites an existing cache entry cleanly.
    f1 = fetch_github_target("https://github.com/acme/app/compare/feat/slash", cache, remote_url=remote)
    assert f1.head_sha == fx["slash_sha"]
    assert f1.base_sha == fx["c1"]

    # Expired deadline inside _dir_bytes raises GitHubFetchError instead of returning success.
    with pytest.raises(GitHubFetchError, match="timed out"):
        github_url._dir_bytes(f1.path, deadline=time.monotonic() - 1.0)

    with pytest.raises(ValueError, match="timeout"):
        fetch_github_target("https://github.com/acme/app", cache, remote_url=remote, timeout=0)
    with pytest.raises(ValueError, match="max_bytes"):
        fetch_github_target("https://github.com/acme/app", cache, remote_url=remote, max_bytes=0)
    with pytest.raises(GitHubURLError):
        fetch_github_target("https://github.com/acme/app", cache, remote_url="   ")


def test_run_bounded_git_kills_process_inflight_on_size_or_timeout(tmp_path: Path) -> None:
    """`_run_bounded_git` terminates a running subprocess in-flight on size overflow or deadline expiry."""
    watch = tmp_path / "watch"
    watch.mkdir()

    # Size breach mid-run: child writes 4 KiB and would sleep 30s if not killed.
    writer = (
        "import pathlib, time; "
        "pathlib.Path('chunk.bin').write_bytes(b'x' * 4096); "
        "time.sleep(30)"
    )
    t0 = time.monotonic()
    with pytest.raises(GitHubFetchError, match="size limit"):
        github_url._run_bounded_git(
            [sys.executable, "-c", writer],
            cwd=watch,
            deadline=t0 + 10.0,
            watch_dir=watch,
            max_bytes=1024,
        )
    assert time.monotonic() - t0 < 5.0

    # Timeout mid-run: child sleeps 30s, terminated once short deadline passes.
    (watch / "chunk.bin").unlink()
    t1 = time.monotonic()
    with pytest.raises(GitHubFetchError, match="timed out"):
        github_url._run_bounded_git(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            cwd=watch,
            deadline=t1 + 0.15,
            watch_dir=watch,
            max_bytes=1024 * 1024,
        )
    assert time.monotonic() - t1 < 5.0


def test_abbreviated_commit_sha_beats_same_named_branch(tmp_path: Path) -> None:
    """`/commit/<7hex>` resolves the matching commit even if a branch has the same 7-hex name (#142)."""
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)
    short_c0 = str(fx["c0"])[:7]

    # Push a branch literally named `<short_c0>` pointing to `c2` (different commit than `c0`).
    branch_repo = tmp_path / "branch_collide"
    _git(tmp_path, "clone", "-q", remote.as_uri(), str(branch_repo))
    _git(branch_repo, "checkout", "-q", "-B", short_c0, str(fx["c2"]))
    _git(branch_repo, "push", "-q", "origin", f"{fx['c2']}:refs/heads/{short_c0}")

    fetched_commit = fetch_github_target(
        f"https://github.com/acme/app/commit/{short_c0}", tmp_path / "c1", remote_url=remote
    )
    assert fetched_commit.head_sha == fx["c0"]

    # Hex-named branches on `tree` / `blob` still resolve the branch itself.
    fetched_tree = fetch_github_target(
        f"https://github.com/acme/app/tree/{short_c0}", tmp_path / "c2", remote_url=remote
    )
    assert fetched_tree.head_sha == fx["c2"]


def test_shallow_merge_base_deepens_past_older_ancestor_and_publish_lock_respects_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shallow merge-base does not stop at older `Y` when a deeper graft hides newer `X`, and lock wait times out."""
    bare = tmp_path / "dag.git"
    _git(tmp_path, "init", "--bare", "-q", "-b", "main", str(bare))
    work = tmp_path / "dag_work"
    _git(tmp_path, "clone", "-q", bare.as_uri(), str(work))
    _git(work, "checkout", "-q", "-B", "main")
    (work / "f.txt").write_text("Y\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "Y")
    y_sha = _git(work, "rev-parse", "HEAD")

    # Branch off Y: 1 commit on side_y, and advance main to X (2 commits from Y).
    _git(work, "checkout", "-q", "-b", "side_y", y_sha)
    (work / "side_y.txt").write_text("from Y\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "side_y")
    side_y_sha = _git(work, "rev-parse", "HEAD")

    _git(work, "checkout", "-q", "main")
    (work / "x1.txt").write_text("x1\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "x1")
    (work / "x2.txt").write_text("X\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "X")
    x_sha = _git(work, "rev-parse", "HEAD")

    # Long branch off X (4 commits so depth step 2 hits shallow boundary on X-branch while side_y reaches Y).
    _git(work, "checkout", "-q", "-b", "feat", x_sha)
    for i in range(4):
        (work / f"p{i}.txt").write_text(f"{i}\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-qm", f"p{i}")
    _git(work, "merge", "--no-ff", "-qm", "merge side_y and feat", side_y_sha)
    head_sha = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-q", "origin", "main", f"{head_sha}:refs/pull/9/head")

    monkeypatch.setattr(github_url, "_FETCH_DEPTH_STEP", 2)
    fetched = fetch_github_target(
        "https://github.com/acme/dag/pull/9", tmp_path / "cache", remote_url=bare, base_ref="main"
    )
    assert fetched.head_sha == head_sha
    assert fetched.base_sha == x_sha  # must NOT return older ancestor Y

    # Bound lock wait in _publish_checkout by remaining deadline.
    dest = tmp_path / "lock_test" / "dest"
    dest.parent.mkdir(parents=True)
    tmp_src = dest.parent / "staging"
    tmp_src.mkdir()
    lock = github_url._dest_lock(dest)
    assert lock.acquire()
    try:
        t0 = time.monotonic()
        with pytest.raises(GitHubFetchError, match="timed out"):
            github_url._publish_checkout(tmp_src, dest, deadline=t0 + 0.05)
        assert time.monotonic() - t0 < 0.5
    finally:
        lock.release()
