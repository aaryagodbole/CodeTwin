"""Connected repositories given by URL: any number of them, synced into .codetwin/repos, analysed offline."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from codetwin.cli import main
from codetwin.config import load
from codetwin.crossrepo.sources import connected, sync, url_problem


def _git(r: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=r, check=True, capture_output=True)


def _dependent(tmp_path: Path, name: str, body: str) -> Path:
    """A git repository whose module uses shop.price.total (the toy library's function)."""
    d = tmp_path / name
    (d / name).mkdir(parents=True)
    (d / "tests").mkdir()
    (d / name / "__init__.py").write_text("")
    (d / name / "use.py").write_text(body)
    (d / "tests" / f"test_{name}.py").write_text(f"from {name}.use import f\n\ndef test_f():\n    assert f\n")
    _git(d, "init", "-q")
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "init")
    return d


@pytest.fixture
def library(toy_repo: Path, tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    web = _dependent(tmp_path, "web", "from shop.price import total\n\ndef f(items):\n    return total(items)\n")
    mobile = _dependent(tmp_path, "mobile", "import shop\n\ndef f():\n    return 1\n")
    admin = _dependent(tmp_path, "admin", "from shop.price import total\n\ndef f(x):\n    return total(x)\n")
    main(["-C", str(toy_repo), "init"])
    cfg = toy_repo / ".codetwin.toml"
    cfg.write_text(cfg.read_text() + f"""
[[repos]]
url = "{web.as_uri()}"

[[repos]]
name = "mobile"
url = "{mobile.as_uri()}"

[[repos]]
name = "admin"
path = "{admin.as_posix()}"
""")
    main(["-C", str(toy_repo), "record"])
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
    return toy_repo, web, mobile, admin


def _crossrepo(repo: Path, capsys: pytest.CaptureFixture[str], *flags: str) -> dict:
    capsys.readouterr()
    assert main(["-C", str(repo), "crossrepo", "--json", *flags]) == 0
    return json.loads(capsys.readouterr().out)


def test_two_urls_and_a_path_are_all_analysed(library, capsys: pytest.CaptureFixture[str]) -> None:
    repo, web, mobile, _admin = library
    before = {r["name"]: r for r in _crossrepo(repo, capsys)["repos"]}
    assert before["web"]["status"] == before["mobile"]["status"] == "not-synced"     # analysis never clones
    assert "codetwin crossrepo --sync" in before["web"]["unknowns"][0]
    assert before["admin"]["status"] == "analysed"

    out = {r["name"]: r for r in _crossrepo(repo, capsys, "--sync")["repos"]}
    assert [out[n]["status"] for n in ("web", "mobile", "admin")] == ["analysed"] * 3
    assert out["web"]["url"] == web.as_uri() and out["admin"]["url"] is None
    assert {c["file"]: c["link"] for c in out["web"]["consumers"]} == {"web/use.py": "uses-changed-symbol"}
    assert {c["file"]: c["link"] for c in out["mobile"]["consumers"]} == {"mobile/use.py": "imports-package"}
    assert (repo / ".codetwin/repos/web/web/use.py").is_file() and (repo / ".codetwin/repos/mobile").is_dir()


def test_sync_updates_a_copy_when_the_remote_moves(library) -> None:
    repo, web, _mobile, _admin = library
    cfg = load(repo)
    assert [s["status"] for s in sync(cfg)] == ["cloned", "cloned", "local"]
    (web / "web" / "more.py").write_text("from shop.price import total\n")
    _git(web, "add", "-A")
    _git(web, "commit", "-qm", "more")
    assert [s["status"] for s in sync(cfg)][:2] == ["updated", "updated"]
    assert (repo / ".codetwin/repos/web/web/more.py").is_file()


def test_bad_entries_are_reported_never_dropped(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    cfg = toy_repo / ".codetwin.toml"
    cfg.write_text(cfg.read_text() + """
[[repos]]
name = "a"
url = "https://github.com/acme/a.git"

[[repos]]
name = "a"
url = "https://github.com/acme/other.git"

[[repos]]
name = "both"
url = "https://github.com/acme/b.git"
path = "../b"

[[repos]]
name = "secret"
url = "https://user:ghp_token@github.com/acme/c.git"

[[repos]]
name = "evil"
url = "ext::sh -c touch% /tmp/pwned"

[[repos]]
name = "nothing"
""")
    got = {(s.name, s.url): s.error for s in connected(load(toy_repo))}
    errors = list(got.values())
    assert errors[0] is None                                              # the first "a" is fine
    assert "unique name" in errors[1] and "not both" in errors[2] and "password or token" in errors[3]
    assert errors[4] is not None and "path or a url" in errors[5]          # ext:: is refused
    assert all(s["status"] == "invalid" for s in sync(load(toy_repo))[1:])


@pytest.mark.parametrize(("url", "ok"), [
    ("https://github.com/acme/web.git", True), ("git@github.com:acme/web.git", True),
    ("ssh://git@github.com/acme/web.git", True), ("file:///srv/git/web.git", True),
    ("-uhttps://x", False), ("ext::sh -c id", False), ("ext::true", False), ("http://github.com/acme/web.git", False),
    ("https://x:y@github.com/a.git", False),
    ("https://ghp_token@github.com/a.git", False),          # a token given as the user name
    ("ssh://git@github.com/a.git", True),                   # ssh names a user, never a secret
])
def test_url_rules(url: str, ok: bool) -> None:
    assert (url_problem(url) is None) is ok


def test_migration_0006_keeps_existing_targets_and_their_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A store from before URL repositories: its analysis targets, consumers and views survive the rebuild."""
    from codetwin.store import db as store_db
    every = store_db._migrations()
    monkeypatch.setattr(store_db, "_migrations", lambda: [m for m in every if m[0] < "0006"])
    with store_db.Store(tmp_path / "e.db") as st:
        con = st.con
        aid = con.execute("insert into impact_analysis (kind, recorded, base_revision_id, tool_version, summary) "
                          "values ('cross-repo', 1, ?, 'x', 's')", (st._revision("a" * 40),)).lastrowid
        rid = st.repository("web", "../web")
        tid = con.execute("insert into analysis_target (analysis_id, repository_id, revision_id, language, status, "
                          "runtime_evidence) values (?,?,null,'python','analysed',0)", (aid, rid)).lastrowid
        con.execute("insert into consumer_file (target_id, file_id, link, is_test) values (?,?,'imports-package',0)",
                    (tid, st._entity("web/use.py", repo=rid)))
        con.commit()
    monkeypatch.setattr(store_db, "_migrations", lambda: every)
    with store_db.Store(tmp_path / "e.db") as st:
        assert st.con.execute("select id, status from analysis_target").fetchall() == [(tid, "analysed")]
        assert st.con.execute("select target_id from consumer_file").fetchall() == [(tid,)]
        st.con.execute("insert into analysis_target (analysis_id, repository_id, status, runtime_evidence) "
                       "values (?, ?, 'not-synced', 0)", (aid, st.repository("mobile")))
        assert st.con.execute("pragma foreign_key_check").fetchall() == []
        assert ("web", "dependsOn", ".") not in st.con.execute("select * from repository_relation").fetchall()


def test_repos_command_lists_and_syncs(library, capsys: pytest.CaptureFixture[str]) -> None:
    repo = library[0]
    capsys.readouterr()
    assert main(["-C", str(repo), "repos", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [(r["name"], r["available"]) for r in rows] == [("web", False), ("mobile", False), ("admin", True)]
    assert main(["-C", str(repo), "repos", "--sync", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r.get("sync") for r in rows] == ["cloned", "cloned", "local"] and all(r["available"] for r in rows)


def test_a_failed_update_keeps_the_last_good_copy(library) -> None:
    """A network or auth error while updating must not delete the copy analysis was using."""
    repo, web, _mobile, _admin = library
    cfg = load(repo)
    sync(cfg)
    copy = repo / ".codetwin/repos/web"
    _git(copy, "remote", "set-url", "origin", web.as_uri())          # still the configured url
    hidden = web.with_name("web-moved")
    web.rename(hidden)                                               # the remote is unreachable now
    try:
        first = sync(cfg)[0]
        assert first["status"] == "failed" and "kept the previous copy" in first["detail"]
        assert (copy / "web" / "use.py").is_file()
    finally:
        hidden.rename(web)


def test_a_failed_clone_leaves_no_folder_that_looks_synced(toy_repo: Path, tmp_path: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    cfg = toy_repo / ".codetwin.toml"
    cfg.write_text(cfg.read_text() + f'\n[[repos]]\nname = "gone"\nurl = "{(tmp_path / "nowhere").as_uri()}"\n')
    loaded = load(toy_repo)
    assert sync(loaded)[0]["status"] == "failed"
    repos = toy_repo / ".codetwin/repos"
    assert not (repos / "gone").exists() and not list(repos.glob(".*partial"))
    assert not connected(loaded)[0].available


def test_repeated_names_are_invalid_and_do_not_break_the_analysis(library, capsys: pytest.CaptureFixture[str]) -> None:
    """Names are compared without case (they become folder names); a repeat is reported, never a crash."""
    repo, _web, mobile, _admin = library
    cfg = repo / ".codetwin.toml"
    cfg.write_text(cfg.read_text() + f'\n[[repos]]\nname = "Mobile"\nurl = "{mobile.as_uri()}"\n'
                   '\n[[repos]]\nname = "odd"\nurl = ["https://github.com/acme/odd.git"]\npath = "../odd"\n')
    errors = {s.name: s.error for s in connected(load(repo))}
    assert "unique name" in (errors["Mobile"] or "") and errors["odd"] == "url must be a string"
    sync(load(repo))
    _crossrepo(repo, capsys)                 # stores the analysis: a repeated name must not break its insert


def test_cached_copy_with_changed_ref_is_not_available_until_resynced(
    toy_repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Changing `ref` from v1 to v2 without --sync reports not-synced/unknown instead of v1 consumers (#138)."""
    from codetwin.crossrepo.sources import Source

    web = _dependent(tmp_path, "web", "from shop.price import total\n\ndef f(items):\n    return total(items)\n")
    _git(web, "tag", "v1")
    (web / "web" / "use.py").write_text("def f():\n    return 1\n")
    (web / "web" / "v2_use.py").write_text("from shop.price import total\n\ndef g(items):\n    return total(items)\n")
    _git(web, "add", "-A")
    _git(web, "commit", "-qm", "v2")
    _git(web, "tag", "v2")

    main(["-C", str(toy_repo), "init"])
    cfg_path = toy_repo / ".codetwin.toml"
    base_cfg = cfg_path.read_text()
    cfg_path.write_text(base_cfg + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\nref = "v1"\n')
    main(["-C", str(toy_repo), "record"])
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))

    # 1. Sync at v1 -> analyses v1's consumer (`web/use.py`).
    v1_out = _crossrepo(toy_repo, capsys, "--sync")["repos"][0]
    assert v1_out["status"] == "analysed"
    assert {c["file"] for c in v1_out["consumers"]} == {"web/use.py"}

    # 2. Switch config to ref = "v2" without --sync -> must report not-synced + unknown, not v1 consumers.
    cfg_path.write_text(base_cfg + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\nref = "v2"\n')
    assert not connected(load(toy_repo))[0].available
    stale_out = _crossrepo(toy_repo, capsys)["repos"][0]
    assert stale_out["status"] == "not-synced" and stale_out["consumers"] == []
    assert "codetwin crossrepo --sync" in stale_out["unknowns"][0]

    # 3. Failed --sync for a missing ref keeps cached copy unavailable for that ref.
    cfg_path.write_text(base_cfg + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\nref = "no-such-ref"\n')
    assert sync(load(toy_repo))[0]["status"] == "failed"
    assert not connected(load(toy_repo))[0].available

    # 4. Sync at v2 -> available again and reports v2's consumer (`web/v2_use.py`).
    cfg_path.write_text(base_cfg + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\nref = "v2"\n')
    v2_out = _crossrepo(toy_repo, capsys, "--sync")["repos"][0]
    assert v2_out["status"] == "analysed"
    assert {c["file"] for c in v2_out["consumers"]} == {"web/v2_use.py"}

    # 5. Removing ref after a ref-pinned sync (or adding a ref after default sync) invalidates availability.
    cfg_path.write_text(base_cfg + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\n')
    assert not connected(load(toy_repo))[0].available
    assert _crossrepo(toy_repo, capsys, "--sync")["repos"][0]["status"] == "analysed"
    cfg_path.write_text(base_cfg + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\nref = "v1"\n')
    assert not connected(load(toy_repo))[0].available

    # 6. An un-marked legacy git clone without codetwin-ref is unavailable when a ref is configured.
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    _git(legacy, "init", "-q")
    _git(legacy, "remote", "add", "origin", web.as_uri())
    assert Source("legacy", legacy, url=web.as_uri()).available
    assert not Source("legacy", legacy, url=web.as_uri(), ref="v1").available


def test_unreadable_ref_marker_and_write_error_keep_state_consistent(
    toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unreadable marker is not treated as legacy, and marker-write failures become failed syncs (#138)."""
    from codetwin.crossrepo import sources
    from codetwin.crossrepo.sources import Source

    web = _dependent(tmp_path, "web", "from shop.price import total\n\ndef f(items):\n    return total(items)\n")
    _git(web, "tag", "v1")
    (web / "web" / "use.py").write_text("def f():\n    return 1\n")
    _git(web, "add", "-A")
    _git(web, "commit", "-qm", "v2")
    _git(web, "tag", "v2")
    mobile = _dependent(tmp_path, "mobile", "import shop\n\ndef f():\n    return 1\n")

    main(["-C", str(toy_repo), "init"])
    cfg_path = toy_repo / ".codetwin.toml"
    base_cfg = cfg_path.read_text()
    cfg_path.write_text(
        base_cfg
        + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\nref = "v1"\n'
        + f'\n[[repos]]\nname = "mobile"\nurl = "{mobile.as_uri()}"\n'
    )
    assert [r["status"] for r in sync(load(toy_repo))] == ["cloned", "cloned"]

    # Corrupt / unreadable marker must fail `available` even after removing `ref`.
    marker = toy_repo / ".codetwin/repos/web/.git/codetwin-ref"
    marker.write_bytes(b"\xff\xfe")
    assert not Source("web", toy_repo / ".codetwin/repos/web", url=web.as_uri()).available

    # Non-regular-file markers (directory or dangling symlink) must also fail `available`, not mimic legacy absence.
    marker.unlink()
    marker.mkdir()
    assert not Source("web", toy_repo / ".codetwin/repos/web", url=web.as_uri()).available
    marker.rmdir()
    try:
        marker.symlink_to(tmp_path / "does-not-exist")
    except OSError:
        pass
    else:
        assert not Source("web", toy_repo / ".codetwin/repos/web", url=web.as_uri()).available
        marker.unlink()

    marker.write_text("v1", encoding="utf-8")

    # Atomic marker write: failing mid-write/replace inside real `_write_ref` preserves `"v1"` instead of truncating.
    cfg_path.write_text(
        base_cfg
        + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\n'
        + f'\n[[repos]]\nname = "mobile"\nurl = "{mobile.as_uri()}"\n'
    )
    real_replace = sources.os.replace

    def fail_marker_replace(src: Path | str, dst: Path | str) -> None:
        if str(dst).endswith("codetwin-ref") and "web" in str(dst):
            raise OSError("disk error during replace")
        real_replace(src, dst)

    monkeypatch.setattr(sources.os, "replace", fail_marker_replace)
    res_atomic = sync(load(toy_repo))
    assert res_atomic[0]["status"] == "failed" and "disk error during replace" in res_atomic[0]["detail"]
    assert res_atomic[1]["status"] == "updated"
    assert marker.read_text(encoding="utf-8") == "v1"
    assert not connected(load(toy_repo))[0].available
    assert not list((toy_repo / ".codetwin/repos/web/.git").glob(".codetwin-ref.*"))
    monkeypatch.undo()

    # Marker write error on update keeps v1 checkout + v1 marker intact and does not abort `mobile`.
    cfg_path.write_text(
        base_cfg
        + f'\n[[repos]]\nname = "web"\nurl = "{web.as_uri()}"\nref = "v2"\n'
        + f'\n[[repos]]\nname = "mobile"\nurl = "{mobile.as_uri()}"\n'
    )
    real_write = sources._write_ref

    def fail_web_write(path: Path, ref: str | None) -> None:
        if path.name == "web" or path.name == ".web.partial":
            raise PermissionError("read-only marker")
        real_write(path, ref)

    monkeypatch.setattr(sources, "_write_ref", fail_web_write)
    res = sync(load(toy_repo))
    assert res[0]["status"] == "failed" and "read-only marker" in res[0]["detail"]
    assert res[1]["status"] == "updated"
    assert marker.read_text(encoding="utf-8") == "v1"
    assert "total(items)" in (toy_repo / ".codetwin/repos/web/web/use.py").read_text(encoding="utf-8")
    assert not connected(load(toy_repo))[0].available

    # Marker write error on clone leaves destination absent and cleans up `.partial`.
    def fail_web_clone_write(path: Path, ref: str | None) -> None:
        if "web_new" in path.name:
            raise PermissionError("read-only marker")
        real_write(path, ref)

    monkeypatch.setattr(sources, "_write_ref", fail_web_clone_write)
    cfg_path.write_text(
        base_cfg + f'\n[[repos]]\nname = "web_new"\nurl = "{web.as_uri()}"\nref = "v2"\n'
    )
    res2 = sync(load(toy_repo))
    assert res2[0]["status"] == "failed" and "read-only marker" in res2[0]["detail"]
    assert not (toy_repo / ".codetwin/repos/web_new").exists()
    assert not (toy_repo / ".codetwin/repos/.web_new.partial").exists()


def test_rmtree_skips_unsupported_callbacks_and_respects_ignore_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_rmtree` never invokes `os.open` with one arg or `chmod` on symlinks, and honours `ignore_errors`."""
    import os

    from codetwin.crossrepo import sources

    target = tmp_path / "cache"
    target.mkdir()
    chmod_calls: list[str] = []
    monkeypatch.setattr(sources.os, "chmod", lambda p, mode: chmod_calls.append(str(p)))

    def fake_rmtree(path: Path, **kwargs: object) -> None:
        cb = kwargs.get("onexc") or kwargs.get("onerror")
        assert callable(cb)
        exc_or_info = (PermissionError, PermissionError("denied"), None) if "onerror" in kwargs else PermissionError("denied")
        cb(os.open, str(path), exc_or_info)

    monkeypatch.setattr(sources.shutil, "rmtree", fake_rmtree)
    sources._rmtree(target, ignore_errors=True)  # must not raise TypeError or PermissionError
    assert not chmod_calls

    with pytest.raises(PermissionError):
        sources._rmtree(target, ignore_errors=False)
