"""Tests for safe GitHub link parsing, ref resolution, and local-fixture fetching (#142)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from codetwin import github_url
from codetwin.github_url import (
    GitHubFetchError,
    GitHubURLError,
    fetch_github_target,
    list_remote_refs,
    parse_github_url,
    resolve_target,
)


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return r.stdout.strip()


def _make_upstream_repo(tmp_path: Path) -> dict[str, object]:
    """Build a local fixture repo with main, a slash-named branch, a tag, a fork PR, and compare history."""
    bare = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", "-b", "main", str(bare))

    work = tmp_path / "work"
    _git(tmp_path, "clone", "-q", bare.as_uri(), str(work))
    _git(work, "checkout", "-q", "-B", "main")
    (work / "README.md").write_text("# demo\n")
    (work / "src").mkdir()
    (work / "src" / "app.py").write_text("def greet():\n    return 'v1'\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "init")
    c0 = _git(work, "rev-parse", "HEAD")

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
    _git(work, "push", "-q", "origin", "main", "feat/slash", "--tags")

    # Create a separate fork repo branching off c1, then push its head to refs/pull/7/head on upstream.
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

    return {
        "remote": bare,
        "c0": c0,
        "c1": c1,
        "c2": c2,
        "slash_sha": slash_sha,
        "pr_head": pr_head,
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


def test_resolve_target_splits_slash_branches_and_sha_links() -> None:
    refs = {"main", "feat/slash", "release/v1/rc1"}

    tree_target = parse_github_url("https://github.com/acme/app/tree/feat/slash/src/sub")
    resolved_tree = resolve_target(tree_target, remote_refs=refs)
    assert resolved_tree.refs == ("feat/slash",)
    assert resolved_tree.path == "src/sub"

    blob_target = parse_github_url("https://github.com/acme/app/blob/release/v1/rc1/README.md")
    resolved_blob = resolve_target(blob_target, remote_refs=refs)
    assert resolved_blob.refs == ("release/v1/rc1",)
    assert resolved_blob.path == "README.md"

    branch_root = parse_github_url("https://github.com/acme/app/tree/feat/slash")
    resolved_root = resolve_target(branch_root, remote_refs=refs)
    assert resolved_root.refs == ("feat/slash",)
    assert resolved_root.path is None

    sha_blob = parse_github_url("https://github.com/acme/app/blob/0123456789abcdef/src/app.py")
    resolved_sha = resolve_target(sha_blob, remote_refs=refs)
    assert resolved_sha.refs == ("0123456789abcdef",)
    assert resolved_sha.path == "src/app.py"


def test_fetch_local_fixtures_all_kinds_including_fork_pr(tmp_path: Path) -> None:
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)
    cache = tmp_path / "cache"

    assert {"main", "feat/slash", "v1.0"}.issubset(list_remote_refs(remote.as_uri()))

    # 1. Repository root
    f_repo = fetch_github_target("https://github.com/acme/app", cache, remote_url=remote)
    assert f_repo.path == (cache / "acme" / "app").resolve()
    assert f_repo.head_sha == fx["c2"]
    assert f_repo.base_sha is None
    assert (f_repo.path / "main_only.txt").is_file()

    # 2. Tree with slash-containing branch + subpath
    f_tree = fetch_github_target(
        "https://github.com/acme/app/tree/feat/slash/src", cache, remote_url=remote
    )
    assert f_tree.target.refs == ("feat/slash",)
    assert f_tree.target.path == "src"
    assert f_tree.head_sha == fx["slash_sha"]
    assert (f_tree.path / "src" / "slash.py").is_file()

    # 3. Blob with tag ref
    f_blob = fetch_github_target(
        "https://github.com/acme/app/blob/v1.0/src/app.py", cache, remote_url=remote
    )
    assert f_blob.target.refs == ("v1.0",)
    assert f_blob.target.path == "src/app.py"
    assert f_blob.head_sha == fx["c0"]
    assert "'v1'" in (f_blob.path / "src" / "app.py").read_text()

    # 4. Fork PR: fetches PR head (`refs/pull/7/head`) AND merge-base (`c1`)
    f_pull = fetch_github_target("https://github.com/acme/app/pull/7", cache, remote_url=remote)
    assert f_pull.target.pull_number == 7
    assert f_pull.head_sha == fx["pr_head"]
    assert f_pull.base_sha == fx["c1"]
    assert (f_pull.path / "fork_note.txt").read_text().strip() == "from fork"
    assert not (f_pull.path / "main_only.txt").exists()

    # 5. Commit SHA (on default branch and on non-default slash branch)
    f_commit = fetch_github_target(
        f"https://github.com/acme/app/commit/{fx['c1']}", cache, remote_url=remote
    )
    assert f_commit.head_sha == fx["c1"]
    assert f_commit.base_sha is None

    f_branch_commit = fetch_github_target(
        f"https://github.com/acme/app/commit/{fx['slash_sha']}", cache, remote_url=remote
    )
    assert f_branch_commit.head_sha == fx["slash_sha"]
    assert (f_branch_commit.path / "src" / "slash.py").is_file()

    # 6. Compare (including slash branch vs main)
    f_cmp = fetch_github_target(
        "https://github.com/acme/app/compare/main...feat/slash", cache, remote_url=remote
    )
    assert f_cmp.head_sha == fx["slash_sha"]
    assert f_cmp.base_sha == fx["c1"]


def test_fetch_deepens_shallow_history_to_find_pr_merge_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)

    # Add 5 more commits on main so merge-base c1 is beyond a 1-commit depth step.
    extra = tmp_path / "extra"
    _git(tmp_path, "clone", "-q", remote.as_uri(), str(extra))
    _git(extra, "checkout", "-q", "main")
    for i in range(5):
        (extra / f"m{i}.txt").write_text(f"{i}\n")
        _git(extra, "add", "-A")
        _git(extra, "commit", "-qm", f"m{i}")
    _git(extra, "push", "-q", "origin", "main")

    monkeypatch.setattr(github_url, "_FETCH_DEPTH_STEP", 2)
    fetched = fetch_github_target("https://github.com/acme/app/pull/7", tmp_path / "cache", remote_url=remote)
    assert fetched.head_sha == fx["pr_head"]
    assert fetched.base_sha == fx["c1"]


def test_fetch_enforces_size_limit_timeout_and_no_hooks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = _make_upstream_repo(tmp_path)
    remote = fx["remote"]
    assert isinstance(remote, Path)
    cache = tmp_path / "cache"

    # Hooks on remote / local config are never executed (`core.hooksPath=/dev/null`).
    hook_flag = tmp_path / "hook-ran.txt"
    (remote / "hooks" / "post-checkout").write_text(f"#!/bin/sh\necho ran > {hook_flag}\n")
    fetched = fetch_github_target("https://github.com/acme/app", cache, remote_url=remote)
    assert fetched.size_bytes > 0
    assert not hook_flag.exists()

    # Size limit failure cleans up `.partial` and leaves no destination directory.
    dest = cache / "acme" / "tiny"
    with pytest.raises(GitHubFetchError, match="size limit"):
        fetch_github_target("https://github.com/acme/tiny", cache, remote_url=remote, max_bytes=10)
    assert not dest.exists()
    assert not (cache / "acme" / ".tiny.partial").exists()

    # Timeout failure raises GitHubFetchError and cleans up `.partial`.
    def timeout_git(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(github_url, "_safe_git", timeout_git)
    with pytest.raises(GitHubFetchError, match="timed out"):
        fetch_github_target("https://github.com/acme/app", tmp_path / "cache2", remote_url=remote, timeout=5)
    assert not (tmp_path / "cache2" / "acme" / ".app.partial").exists()


def test_fetch_error_paths_and_orphan_compare(tmp_path: Path) -> None:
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

    with pytest.raises(ValueError, match="timeout"):
        fetch_github_target("https://github.com/acme/app", cache, remote_url=remote, timeout=0)
    with pytest.raises(ValueError, match="max_bytes"):
        fetch_github_target("https://github.com/acme/app", cache, remote_url=remote, max_bytes=0)
    with pytest.raises(GitHubURLError):
        fetch_github_target("https://github.com/acme/app", cache, remote_url="   ")
