"""The dependency guard (#156). No network: `fixtures/registry/recorded.json` holds real npm, PyPI and download
answers of 23 December 2026, trimmed to the fields the code reads, with maintainer names replaced. Ages are made
deterministic by moving the clock, not by editing the answers."""
import http.client
import json
import urllib.request
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import sh

from codetwin.evidence.dependencies import Dep, added, exact_version, locked_versions, parse
from codetwin.evidence.registry import (
    MISSING,
    PRESENT,
    UNVERIFIED,
    Registry,
    default_cache,
    http_get,
    one_edit_apart,
    similar_popular,
)
from codetwin.review import ReviewContext, run, select_analyzers

RECORDED = json.loads((Path(__file__).parent / "fixtures" / "registry" / "recorded.json").read_text())
URLS = {"https://registry.npmjs.org/": ("npm", "package"), "https://pypi.org/pypi/": ("pypi", "package"),
        "https://api.npmjs.org/downloads/point/last-week/": ("npm", "downloads"),
        "https://pypistats.org/api/packages/": ("pypi", "downloads")}
RECORDED_AT = "2026-12-23T12:00:00+00:00"


class Net:
    """Serves the recorded answers and remembers which URLs were asked for."""

    def __init__(self, status: int | None = None) -> None:
        self.status, self.urls = status, []

    def __call__(self, url: str) -> tuple[int, bytes]:
        self.urls.append(url)
        if self.status == 0:
            raise TimeoutError("timed out")
        if self.status:
            return self.status, b""
        prefix = next(p for p in URLS if url.startswith(p))
        eco, kind = URLS[prefix]
        status, doc = RECORDED[f"{eco}:{url[len(prefix):].split('/')[0]}"][kind]
        return status, json.dumps(doc).encode()


def _at(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


@pytest.fixture(autouse=True)
def _online(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CODETWIN_OFFLINE", raising=False)        # the developer's shell must not decide


def _clean(review) -> bool:
    """No finding, and no note either: a crashed analyzer has no findings but leaves a note."""
    return review.findings == [] and review.notes == []


def _review(repo: Path, files: dict[str, str], now: str = RECORDED_AT, net: Net | None = None, **settings):
    """Review the working tree after writing `files`, with the guard switched on."""
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    settings = {"registry": True, **settings}
    cfg = SimpleNamespace(section=lambda _: {"dependencies": settings}, alpha=0.1)
    ctx = ReviewContext(root=repo, decision={"decision": "proceed"}, changed={}, cfg=cfg, options={
        "history_rev": "HEAD", "head_rev": None, "clock": lambda: _at(now),
        "registry": Registry(fetch=net or Net(), clock=lambda: _at(now))})
    return run(ctx, select_analyzers(["dependency_guard"]))


def _npm(**deps: str) -> dict[str, str]:
    return {"package.json": json.dumps({"dependencies": deps}, indent=2)}


def test_a_missing_package_is_reported_at_its_line_and_does_not_block(toy_repo: Path) -> None:
    review = _review(toy_repo, {"requirements.txt": "# deps\nreqeusts>=2\n"})
    [f] = review.findings
    assert (f.rule, f.severity, f.path, f.start_line) == ("CT009", "medium", "requirements.txt", 2)
    assert f.title == "`reqeusts` is not on PyPI" and "Did you mean `requests`?" in (f.suggestion or "")
    assert not review.blocking


def test_a_normal_package_is_not_reported(toy_repo: Path) -> None:
    review = _review(toy_repo, {**_npm(express="^4.21.2"), "requirements.txt": "iniconfig\n"})
    assert review.findings == [] and review.notes == []


def test_a_version_published_three_days_ago(toy_repo: Path) -> None:
    now = "2026-10-09T23:00:00+00:00"                            # iniconfig 2.3.1: 2026-10-06T22:48
    [f] = _review(toy_repo, {"requirements.txt": "iniconfig>=2\n"}, now).findings
    assert f.severity == "low" and f.title == "`iniconfig` 2.3.1 was published less than 7 days ago"
    assert "version 2.3.1 (the latest; the manifest gives no exact version) published 3 days ago" in f.evidence
    assert _clean(_review(toy_repo, {"requirements.txt": "iniconfig==2.0.0\n"}, now))       # an old version
    assert _clean(_review(toy_repo, {"requirements.txt": "iniconfig>=2\n"}, now, min_age_days=2))


def test_a_range_is_resolved_with_the_lockfile(toy_repo: Path) -> None:
    now = "2026-10-09T23:00:00+00:00"
    files = {"pyproject.toml": '[project]\nname = "x"\ndependencies = [\n  "iniconfig>=2",\n]\n',
             "uv.lock": '[[package]]\nname = "iniconfig"\nversion = "2.0.0"\n'}
    assert _clean(_review(toy_repo, files, now))


def test_a_package_first_published_three_days_ago(toy_repo: Path) -> None:
    [f] = _review(toy_repo, {"requirements.txt": "iniconfig==0.1\n"}, "2010-10-15T18:00:00+00:00").findings
    assert f.severity == "medium" and "first published 3 days ago" in f.evidence


def test_a_look_alike_is_reported_only_while_young_or_rarely_used(toy_repo: Path) -> None:
    [f] = _review(toy_repo, _npm(expres="0.0.1"), "2012-10-20T04:00:00+00:00").findings
    assert f.title == "`expres` looks like `express`"
    assert _clean(_review(toy_repo, _npm(expres="0.0.5")))             # 14 years old, 5,404 downloads a week


def test_a_name_npm_seized_is_reported(toy_repo: Path) -> None:
    [f] = _review(toy_repo, _npm(axois="1.0.0")).findings
    assert "security team" in f.title and f.suggestion == "Did you mean `axios`?"


@pytest.mark.parametrize("status", [0, 429, 503, 302])
def test_a_failed_lookup_is_a_note_never_missing(toy_repo: Path, status: int) -> None:
    review = _review(toy_repo, {"requirements.txt": "reqeusts\n"}, net=Net(status))
    assert review.findings == [] and "no clear answer for 1 added" in review.notes[0]


def test_nothing_is_sent_when_off_offline_or_ignored(toy_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files, net = {"requirements.txt": "reqeusts\n"}, Net()
    assert "lookups are off" in _review(toy_repo, files, net=net, registry=False).notes[0]
    assert _clean(_review(toy_repo, files, net=net, ignore=["req*"]))
    assert _clean(_review(toy_repo, {"requirements.txt": "Acme_utils\n"}, net=net, ignore="acme-*"))
    monkeypatch.setenv("CODETWIN_OFFLINE", "1")
    assert "lookups are off" in _review(toy_repo, files, net=net).notes[0]
    assert net.urls == []


def test_only_added_names_are_looked_up(toy_repo: Path) -> None:
    (toy_repo / "requirements.txt").write_text("reqeusts==1\n")
    sh(toy_repo, "git", "add", "-A")
    sh(toy_repo, "git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "deps")
    net = Net()
    moved = {"requirements.txt": "", "pyproject.toml": '[project]\ndependencies = ["Reqeusts==2"]\n'}
    assert _clean(_review(toy_repo, moved, net=net)) and net.urls == []


def test_the_cache_answers_again_and_expires(tmp_path: Path) -> None:
    net, now, cache = Net(), [1_800_000_000.0], tmp_path / "state" / "cache.json"
    for name, state in (("express", PRESENT), ("reqeusts", MISSING)):
        reg = Registry(cache, net, lambda: now[0])
        assert reg.lookup("npm" if name == "express" else "pypi", name).state == state
        reg.save()
    asked = len(net.urls)
    again = Registry(cache, net, lambda: now[0] + 1800)
    assert again.lookup("npm", "express").downloads == 222346248 and again.lookup("pypi", "reqeusts").state == MISSING
    assert len(net.urls) == asked
    later = Registry(cache, net, lambda: now[0] + 7200)                       # "missing" is asked again after 1 hour
    later.lookup("npm", "express")
    later.lookup("pypi", "reqeusts")
    assert len(net.urls) == asked + 1
    cache.write_text("{broken")
    assert Registry(cache, net).lookup("pypi", "reqeusts").state == MISSING


def test_a_name_that_is_not_a_package_name_never_reaches_a_url() -> None:
    net = Net()
    for eco, name in (("npm", "../../evil"), ("npm", "a?b=c"), ("pypi", "x/../y"), ("npm", "@a/b/c")):
        assert Registry(fetch=net).lookup(eco, name).state == UNVERIFIED
    assert net.urls == []
    with pytest.raises(OSError, match="https"):
        http_get("file:///etc/hosts")


def test_scoped_names_are_encoded() -> None:
    net = Net(404)
    Registry(fetch=net).lookup("npm", "@scope/pkg")
    assert net.urls == ["https://registry.npmjs.org/@scope%2Fpkg"]


def test_look_alikes() -> None:
    assert similar_popular("pypi", "reqeusts") == ["requests"]                # a swap is one edit
    assert similar_popular("pypi", "typing_extensions") == []                 # the same package (PEP 503)
    assert similar_popular("npm", "lodash-debounce") == ["lodash.debounce"]   # npm does not fold separators
    assert similar_popular("npm", "express") == [] and similar_popular("npm", "vuw") == []
    assert one_edit_apart("abc", "abcd") and one_edit_apart("abcd", "bcd") and one_edit_apart("ab", "ba")
    assert not one_edit_apart("abcd", "abcd") and not one_edit_apart("abcd", "badc")


def test_manifests() -> None:
    req = "-r base.txt\nFlask[async]>=2 ; python_version > '3.8'  # web\ngit+https://x/y\nfoo @ https://x/y.whl\n" \
          "bar==1.2 \\\n    --hash=sha256:00\n./local\nbaz==1.0 --hash=sha256:11\n"
    assert [(d.name, d.spec, d.line) for d in parse("dev-requirements.txt", req)] == \
        [("Flask", ">=2", 2), ("bar", "==1.2", 5), ("baz", "==1.0", 8)]
    toml = ('[project]\ndependencies = ["a>=1"]\n[project.optional-dependencies]\nx = ["b"]\n[dependency-groups]\n'
            'dev = ["c", {include-group = "x"}]\n[tool.poetry.dependencies]\npython = "^3.11"\nd = "^1"\n'
            'e = {path = "../e"}\n')
    assert [(d.name, d.line) for d in parse("pyproject.toml", toml)] == [("a", 2), ("b", 4), ("c", 6), ("d", 9)]
    pkg = json.dumps({"dependencies": {"a": "^1", "b": "file:../b", "c": "user/repo", "d": "npm:x@1"},
                      "devDependencies": {"@s/e": "1.0.0"}}, indent=1)
    assert [d.name for d in parse("web/package.json", pkg)] == ["a", "@s/e"]
    assert parse("package.json", '{"dependencies":{"a":"1"}}')[0].line == 1
    for broken in ("{", "[]", '{"dependencies": []}'):
        assert parse("package.json", broken) == []
    assert parse("pyproject.toml", "project = 3") == [] and parse("src/a.py", "x") == []
    assert [d.name for d in added({}, {"requirements.txt": "a\nA\nb"})] == ["a", "b"]


def test_versions() -> None:
    def dep(eco: str, spec: str, path: str = "web/package.json") -> Dep:
        return Dep(eco, "pkg", spec, path, 1)

    assert exact_version(dep("npm", "1.2.3")) == "1.2.3" and exact_version(dep("npm", "^1.2.3")) is None
    assert exact_version(dep("pypi", "==1.2")) == "1.2" and exact_version(dep("pypi", "==1.*")) is None
    v3 = {"package-lock.json": '{"packages": {"node_modules/pkg": {"version": "1.4.0"}}}'}
    assert locked_versions(dep("npm", "^1"), v3.get) == ["1.4.0"]                # the workspace root's lockfile
    v1 = {"web/package-lock.json": '{"dependencies": {"pkg": {"version": "1.5.0"}}}', **v3}
    assert locked_versions(dep("npm", "^1"), v1.get) == ["1.5.0"]
    assert locked_versions(dep("npm", "^1"), {"package-lock.json": "{"}.get) == []


def test_private_sources_and_local_files_are_not_registry_packages() -> None:
    toml = ('[project]\nname = "requests-foo"\ndependencies = ["acme_core", "pytest-cov",\n "pytest"]\n'
            '[tool.uv.sources]\nacme-core = {workspace = true}\n'
            '[tool.poetry.dependencies]\nsecret = {version = "1", source = "corp"}\npinned = "1.2.3"\n')
    got = parse("pyproject.toml", toml)
    assert [(d.name, d.line) for d in got] == [("pytest-cov", 3), ("pytest", 4), ("pinned", 9)]
    assert exact_version(got[-1]) == "1.2.3"
    assert [d.name for d in parse("requirements.txt", "\ufeffa\nlibs/acme\nacme-1.0-py3-none-any.whl\nb\n")] == ["a", "b"]
    assert parse("package.json", '\ufeff{"dependencies": {"a": "1"}}') != []


def test_a_workspace_uses_its_own_locked_version() -> None:
    lock = {"package-lock.json": json.dumps({"packages": {
        "node_modules/pkg": {"version": "1.0.0"}, "web/node_modules/pkg": {"version": "2.0.0"}}})}
    assert locked_versions(Dep("npm", "pkg", "^2", "web/package.json", 1), lock.get) == ["2.0.0"]
    assert locked_versions(Dep("npm", "pkg", "^1", "api/package.json", 1), lock.get) == ["1.0.0"]


def test_a_short_pin_matches_the_release_and_an_unknown_one_is_a_note(toy_repo: Path) -> None:
    now = "2023-01-09T12:00:00+00:00"                            # iniconfig 2.0.0: 2023-01-07
    [f] = _review(toy_repo, {"requirements.txt": "iniconfig==2.0\n"}, now).findings
    assert "2.0.0 was published less than 7 days ago" in f.title
    review = _review(toy_repo, {"requirements.txt": "iniconfig==9.9\n"})
    assert review.findings == [] and "iniconfig 9.9" in review.notes[0]


def test_a_manifest_that_does_not_parse_is_a_note(toy_repo: Path) -> None:
    assert "do not parse: package.json" in _review(toy_repo, {"package.json": "{"}).notes[0]


def test_a_truncated_answer_is_unverified(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args, **kwargs):
        raise http.client.IncompleteRead(b"")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", broken)
    assert Registry().lookup("npm", "express").state == UNVERIFIED


def _doc(eco: str, **changes) -> Net:
    """The recorded normal package with some fields of the answer replaced."""
    name = {"npm": "express", "pypi": "iniconfig"}[eco]
    net, recorded = Net(), RECORDED[f"{eco}:{name}"]["package"][1]

    def fetch(url: str) -> tuple[int, bytes]:
        if "/last-week/" in url or "pypistats" in url:
            return net(url)
        return 200, json.dumps({**recorded, **changes}).encode()

    return fetch                                                  # type: ignore[return-value]


def test_a_poetry_source_covers_the_pep_621_entry() -> None:
    toml = ('[project]\ndependencies = ["acme-core>=1", "b"]\n'
            '[tool.poetry.dependencies]\nAcme_Core = {source = "corp"}\n')
    assert [d.name for d in parse("pyproject.toml", toml)] == ["b"]


def test_lockfiles_in_parent_folders_and_malformed_versions() -> None:
    dep = Dep("npm", "pkg", "^1", "web/packages/ui/package.json", 1)
    lock = {"web/package-lock.json": '{"packages": {"packages/ui/node_modules/pkg": {"version": "1.5.0"}}}',
            "package-lock.json": '{"packages": {"node_modules/pkg": {"version": "1.0.0"}}}'}
    assert locked_versions(dep, lock.get) == ["1.5.0"]
    bad = {"package-lock.json": '{"packages": {"node_modules/pkg": {"version": ["1.2.3"]}}}',
           "uv.lock": '[[package]]\nname = "pkg"\nversion = 3\n'}
    assert locked_versions(dep, bad.get) == [] and locked_versions(Dep("pypi", "pkg", "", "p.toml", 1), bad.get) == []


def test_the_newest_of_several_locked_versions_counts(toy_repo: Path) -> None:
    lock = "".join(f'[[package]]\nname = "iniconfig"\nversion = "{v}"\n' for v in ("2.0.0", "2.3.1"))
    review = _review(toy_repo, {"requirements.txt": "iniconfig>=2\n", "uv.lock": lock}, "2026-10-09T23:00:00+00:00")
    assert [f.title for f in review.findings] == ["`iniconfig` 2.3.1 was published less than 7 days ago"]


def test_malformed_and_unpublished_answers(toy_repo: Path) -> None:
    for eco, bad in (("npm", {"dist-tags": {"latest": 5}}), ("pypi", {"info": {"version": ["1"]}})):
        name = "express" if eco == "npm" else "iniconfig"
        assert Registry(fetch=_doc(eco, **bad)).lookup(eco, name).state == UNVERIFIED
    [f] = _review(toy_repo, _npm(express="^4"), net=_doc("npm", time={"unpublished": {}})).findings
    assert f.evidence == ["npm lists it as unpublished"]


def test_a_latest_version_without_a_publish_time_is_a_note(toy_repo: Path) -> None:
    review = _review(toy_repo, {"requirements.txt": "iniconfig\n"}, net=_doc("pypi", info={"version": "99.0"}))
    assert review.findings == [] and "no publish time for iniconfig 99.0" in review.notes[0]


def test_missing_download_numbers_are_a_note_and_not_cached(toy_repo: Path, tmp_path: Path) -> None:
    net = Net()

    def no_stats(url: str) -> tuple[int, bytes]:
        return (503, b"") if "/last-week/" in url else net(url)

    review = _review(toy_repo, _npm(expres="0.0.5"), net=no_stats)              # type: ignore[arg-type]
    assert review.findings == [] and "expres is one typo away from express" in review.notes[0]
    cache = tmp_path / "cache.json"
    reg = Registry(cache, no_stats)
    assert reg.lookup("npm", "expres").downloads is None
    reg.save()
    assert Registry(cache, net).lookup("npm", "expres").downloads == 5404


def test_a_pull_request_cannot_change_its_own_settings(toy_repo: Path) -> None:
    """With a head commit (a pull request) the settings come from the base commit."""
    def commit(files: dict[str, str]) -> None:
        for name, text in files.items():
            (toy_repo / name).write_text(text)
        sh(toy_repo, "git", "add", "-A")
        sh(toy_repo, "git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "c")

    def review(net: Net):
        cfg = SimpleNamespace(section=lambda _: {"dependencies": {"registry": True, "ignore": ["*"]}}, alpha=0.1)
        ctx = ReviewContext(root=toy_repo, decision={}, changed={}, cfg=cfg, options={
            "history_rev": "HEAD~1", "head_rev": "HEAD", "registry": Registry(fetch=net)})
        return run(ctx, select_analyzers(["dependency_guard"]))

    commit({"requirements.txt": "reqeusts\n", ".codetwin.toml": "[review.dependencies]\nregistry = true\n"})
    net = Net()
    assert "lookups are off" in review(net).notes[0] and net.urls == []         # switched on only by the change
    commit({"requirements.txt": "", "dev-requirements.txt": "",
            ".codetwin.toml": "[review.dependencies]\nregistry = true\n"})
    commit({"requirements.txt": "reqeusts\n",
            ".codetwin.toml": '[review.dependencies]\nregistry = true\nignore = ["*"]\n'})
    assert [f.rule for f in review(Net()).findings] == ["CT009"]                # hidden only by the change


def test_the_cache_is_outside_the_checkout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert default_cache() == tmp_path / "codetwin" / "registry.json"
