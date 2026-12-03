"""Study v5, mixed repositories: records the commit history of repositories that hold a Python code base and a
TypeScript/JavaScript front end with tests in both, in the layout of the multi-language study (pilot/v4), so that
pilot/v4/analyze_v4.py analyses it unchanged.

For every evaluated change (parent, commit) we record, with CodeTwin's multi-language adapter (codetwin.lang):
  snap/<sha>.json   static facts of both languages and one per-test-file coverage run over a fixed test universe
  commits/<i>_<sha>.json
      the changed lines per file (both languages), the test files the change adds or modifies, co-change history

The test universe is the same for every commit of a project, so that consecutive changes share their snapshots:
a deterministic sample of up to --max-tests test files per language (chosen by a hash of the path, so a file is
either always or never in the sample) plus every test file that some evaluated change adds or modifies. Unlike
the pull-request replication in pilot/v4, every test of the universe runs on both versions, so file-level
coverage is not safe by construction here. No faults are seeded.

Usage:
    python mixed_collect.py --project mitmproxy --commits 80 --shard 0/10 --out data
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v4"))
from mswe_inside import facts_to_dict, loc_of, run_to_dict  # noqa: E402

CUTOFF = "2026-11-10T00:00:00Z"     # same cutoff as the Python study

# name: git url, .codetwin.toml content (as a dict), dependency installs (lock file, command, folder)
PROJECTS = {
    "mitmproxy": {
        "url": "https://github.com/mitmproxy/mitmproxy",
        "toml": {"project": {"languages": ["python", "javascript"]},
                 "lang": {"python": {"source_dirs": ["mitmproxy"], "tests_dir": "test"},
                          "javascript": {"source_dirs": ["web/src"], "tests_dir": "web/src"}}},
        "installs": [("web/package-lock.json", ["npm", "ci", "--no-audit", "--no-fund"], "web")],
    },
    "locust": {
        "url": "https://github.com/locustio/locust",
        "toml": {"project": {"languages": ["python", "javascript"]},
                 "lang": {"python": {"source_dirs": ["locust"], "tests_dir": "locust/test"},
                          "javascript": {"source_dirs": ["locust/webui/src"], "tests_dir": "locust/webui/src"}}},
        "installs": [("locust/webui/yarn.lock", ["yarn", "install", "--immutable"], "locust/webui")],
    },
    # Go back ends with a TypeScript / JavaScript front end
    "authelia": {
        "url": "https://github.com/authelia/authelia",
        "toml": {"project": {"languages": ["go", "javascript"]},
                 "lang": {"go": {"source_dirs": ["internal", "cmd"], "tests_dir": "internal"},
                          "javascript": {"source_dirs": ["web/src"], "tests_dir": "web/src"}}},
        "installs": [("web/pnpm-lock.yaml", ["pnpm", "install", "--frozen-lockfile"], "web")],
    },
    "navidrome": {
        "url": "https://github.com/navidrome/navidrome",
        "toml": {"project": {"languages": ["go", "javascript"]},
                 "lang": {"go": {"source_dirs": ["."], "tests_dir": "."},
                          "javascript": {"source_dirs": ["ui/src"], "tests_dir": "ui/src"}}},
        "installs": [("ui/package-lock.json", ["npm", "ci", "--no-audit", "--no-fund"], "ui")],
    },
    # three languages in one repository: Python, TypeScript/JavaScript (server UI) and Java (client)
    "mlflow": {
        "url": "https://github.com/mlflow/mlflow",
        "toml": {"project": {"languages": ["python", "javascript", "java"]},
                 "lang": {"python": {"source_dirs": ["mlflow"], "tests_dir": "tests"},
                          "javascript": {"source_dirs": ["mlflow/server/js/src"], "tests_dir": "mlflow/server/js/src"},
                          "java": {"source_dirs": ["mlflow/java"], "tests_dir": "mlflow/java"}}},
        "installs": [("mlflow/server/js/yarn.lock", ["yarn", "install", "--frozen-lockfile"], "mlflow/server/js")],
    },
}

# Single-language projects recorded with the same protocol (full history, fixed test universe, every test on
# both versions), so that every language has history data of the same kind as the Python study.
SINGLE = {
    "gin":         ("https://github.com/gin-gonic/gin", "go", []),
    "echo":        ("https://github.com/labstack/echo", "go", []),
    "h3":          ("https://github.com/unjs/h3", "javascript", [("pnpm-lock.yaml", ["pnpm", "install", "--frozen-lockfile"], ".")]),
    "axios":       ("https://github.com/axios/axios", "javascript", [("package-lock.json", ["npm", "ci", "--no-audit", "--no-fund"], ".")]),
    "hanami":      ("https://github.com/hanami/hanami", "ruby", [("Gemfile", ["bundle", "install", "--jobs", "4"], ".")]),
    "serde_json":  ("https://github.com/serde-rs/json", "rust", []),
    "regex":       ("https://github.com/rust-lang/regex", "rust", []),
    "jsoup":       ("https://github.com/jhy/jsoup", "java", []),
    "jackson-core": ("https://github.com/FasterXML/jackson-core", "java", []),
    "grape":       ("https://github.com/ruby-grape/grape", "ruby", [("Gemfile", ["bundle", "install", "--jobs", "4"], ".")]),
    "carbon":      ("https://github.com/briannesbitt/Carbon", "php", [("composer.json", ["composer", "install", "--no-interaction", "--no-progress"], ".")]),
    "polly":       ("https://github.com/App-vNext/Polly", "csharp", []),
}
for _name, (_url, _lang, _installs) in SINGLE.items():
    PROJECTS[_name] = {"url": _url, "toml": {"project": {"languages": [_lang]}}, "installs": _installs, "kind": "single"}
# h3 declares pnpm as its package manager, so npm (npx) refuses to run its tools
PROJECTS["h3"]["toml"]["runner"] = {"test_command": "pnpm exec vitest run --coverage.enabled=true --coverage.provider=v8 "
                                                    "--coverage.reporter=lcov --coverage.reportsDirectory={cov_dir} {test}"}
# axios: unit tests only (its browser tests need Chromium, Firefox and WebKit)
PROJECTS["axios"]["dirs"] = (["lib"], "tests/unit")
# grape starts SimpleCov in its spec helper, which stops the coverage that CodeTwin's Ruby runner records
PROJECTS["grape"]["note"] = "excluded: SimpleCov in the spec helper conflicts with CodeTwin's Ruby coverage"


def sh(cmd, cwd, timeout=3600):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def git(repo, *args):
    r = sh(["git", "-c", "user.name=study", "-c", "user.email=study@example.com", *args], repo)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[:500]}")
    return r.stdout


def make_adapter(repo: Path, spec: dict, timeout: int):
    from codetwin import lang
    from codetwin.config import Config
    raw = json.loads(json.dumps(spec["toml"]))
    raw["runner"] = {**raw.get("runner", {}), "timeout": timeout, "workers": 2}
    src, tests = spec.get("dirs", (["."], "."))
    a = lang.get(Config(root=repo, language="auto", source_dirs=list(src), tests_dir=tests, raw=raw))
    if not hasattr(a, "of"):                      # one language: no Multi wrapper
        a.of = lambda path, _a=a: _a if path.split("::", 1)[0].endswith(_a.extensions) else None
    return a


def hkey(path: str) -> int:
    return int(hashlib.sha1(path.encode()).hexdigest()[:12], 16)


def pick_commits(repo: Path, adapter, n: int) -> list[str]:
    log = git(repo, "log", "--first-parent", f"--before={CUTOFF}", "--format=%H %P", "-n", "4000", "HEAD").splitlines()
    chosen = []
    for line in log:
        sha, *parents = line.split()
        if not parents:
            continue
        files = git(repo, "diff", "--name-only", parents[0], sha).split()
        if any(adapter.is_source(f) for f in files):
            chosen.append(sha)
        if len(chosen) == n + 1:
            break
    chosen.reverse()
    return chosen


class Installer:
    """Installs the front end's dependencies, again only when its lock file changes."""
    def __init__(self, repo: Path, installs):
        self.repo, self.installs, self.done = repo, installs, {}

    def ensure(self):
        for lock, cmd, folder in self.installs:
            p = self.repo / lock
            digest = hashlib.sha1(p.read_bytes()).hexdigest() if p.exists() else None
            if digest is None or self.done.get(lock) == digest:
                continue
            t0 = time.time()
            r = sh(cmd, self.repo / folder, timeout=1800)
            ok = r.returncode == 0
            print(f"[mixed] {' '.join(cmd)} in {folder}: {'ok' if ok else 'FAILED'} ({time.time() - t0:.0f}s)", flush=True)
            if not ok:
                print((r.stdout + r.stderr)[-1500:], flush=True)
            self.done[lock] = digest


def snapshot(repo, spec, sha, universe_rule, out, installer, timeout):
    target = out / "snap" / f"{sha}.json"
    if target.exists():
        return json.loads(target.read_text())
    git(repo, "checkout", "-q", "-f", sha)
    # -fd, not -fdx: ignored files hold the installed dependencies (node_modules, yarn's .pnp.cjs, egg-info)
    git(repo, "clean", "-q", "-fd")
    installer.ensure()
    adapter = make_adapter(repo, spec, timeout)
    present = adapter.list_tests()
    universe = sorted(t for t in present if universe_rule(t))
    t0 = time.time()
    try:
        facts = adapter.facts()
    except Exception as e:  # noqa: BLE001  (a grammar that cannot be loaded must not stop the shard)
        print(f"[mixed] {sha[:10]} static facts failed: {type(e).__name__}: {str(e)[:200]}", flush=True)
        facts = {}
    run = adapter.run_suite(sha, universe, timeout=timeout * max(1, len(universe)) + 600)
    n_cov = sum(1 for t in run.covered.values() if t)
    if n_cov == 0 and universe:
        rl = repo / ".codetwin" / "runner.log"
        tail = rl.read_text(errors="replace")[-3000:] if rl.exists() else "(no runner.log)"
        print(f"[mixed] {sha[:10]}: no coverage; notes {run.notes[:5]}; failing {run.failing[:5]}", flush=True)
        print("\n".join("[runner] " + x for x in tail.splitlines()[-40:]), flush=True)
    langs = {}
    for t in universe:
        a = adapter.of(t)
        langs.setdefault(a.name if a else "?", []).append(t)
    print(f"[mixed] {sha[:10]}: {len(universe)} of {len(present)} test files "
          f"({', '.join(f'{k} {len(v)}' for k, v in sorted(langs.items()))}), {n_cov} with coverage, "
          f"{len({x.split('::')[0] for x in run.failing})} failing, {time.time() - t0:.0f}s", flush=True)
    s = {"sha": sha, "date": git(repo, "log", "-1", "--format=%cI", sha).strip(),
         "subject": git(repo, "log", "-1", "--format=%s", sha).strip(),
         "tests_present": present, "static": facts_to_dict(facts), "loc": loc_of(repo, facts),
         "run": run_to_dict(run), "universe_by_language": {k: len(v) for k, v in langs.items()}}
    target.write_text(json.dumps(s))
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True, choices=sorted(PROJECTS))
    ap.add_argument("--commits", type=int, default=80)
    ap.add_argument("--smoke", action="store_true", help="record only the first two changes (pipeline check)")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--max-tests", type=int, default=40, help="sampled test files per language")
    ap.add_argument("--timeout", type=int, default=180, help="seconds per test file")
    ap.add_argument("--out", default="data")
    args = ap.parse_args()
    spec = PROJECTS[args.project]
    i_sh, k = map(int, args.shard.split("/"))

    repo = HERE / "repos" / args.project
    if not repo.exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        r = sh(["git", "clone", "-q", spec["url"], str(repo)], HERE)
        if r.returncode:
            sys.exit(r.stderr)
    head = git(repo, "rev-parse", "HEAD").strip()
    adapter = make_adapter(repo, spec, args.timeout)
    commits = pick_commits(repo, adapter, args.commits)
    changes = list(zip(commits, commits[1:]))
    if not changes:
        sys.exit(f"[mixed] {args.project}: no commit before the cutoff changes a source file")

    # fixed universe: per-language hash sample (threshold set on the newest commit) + the window's changed tests
    git(repo, "checkout", "-q", "-f", commits[-1])
    adapter = make_adapter(repo, spec, args.timeout)
    thresholds = {}
    for t in adapter.list_tests():
        a = adapter.of(t)
        thresholds.setdefault(a.name if a else "?", []).append(hkey(t))
    cut = {name: sorted(hs)[min(args.max_tests, len(hs)) - 1] for name, hs in thresholds.items() if hs}
    window_tests = set()
    for parent, sha in changes:
        window_tests.update(f for f in git(repo, "diff", "--name-only", parent, sha).split() if adapter.is_test(f))

    def universe_rule(t: str) -> bool:
        a = adapter.of(t)
        name = a.name if a else "?"
        return t in window_tests or (name in cut and hkey(t) <= cut[name])

    prefix = "single" if spec.get("kind") == "single" else "mixed"
    out = Path(args.out) / f"{prefix}_{args.project}"
    (out / "snap").mkdir(parents=True, exist_ok=True)
    (out / "commits").mkdir(parents=True, exist_ok=True)
    if i_sh == 0:
        meta = {"project": f"{prefix}_{args.project}", "url": spec["url"], "mode": "history", "language": adapter.name,
                "spec": [spec["url"], ".", [], ".", ["."], spec["toml"]], "head": head,
                "changes": [list(c) for c in changes], "sample_per_language": args.max_tests,
                "window_tests": sorted(window_tests), "python": sys.version.split()[0]}
        (out / "meta.json").write_text(json.dumps(meta, indent=1))
        (out / "lang.json").write_text(json.dumps({"language": adapter.name, "extensions": list(adapter.extensions),
                                                   "runner": adapter.describe()}))
    installer = Installer(repo, spec["installs"])
    from codetwin.evidence.diff import changed_lines
    from dataclasses import asdict

    lo, hi = len(changes) * i_sh // k, len(changes) * (i_sh + 1) // k
    if args.smoke:
        lo, hi = (len(changes) - 2, len(changes)) if i_sh == 0 else (0, 0)
    for i, (parent, sha) in enumerate(changes):
        if not lo <= i < hi:
            continue
        target = out / "commits" / f"{i:03d}_{sha[:10]}.json"
        if target.exists():
            continue
        try:
            snapshot(repo, spec, parent, universe_rule, out, installer, args.timeout)
            snapshot(repo, spec, sha, universe_rule, out, installer, args.timeout)
            diff = changed_lines(repo, parent, sha, adapter.extensions)
            changed_tests = sorted(f for f in diff if adapter.is_test(f))
            history, cur, files = [], None, []
            for line in git(repo, "log", "-n", "300", "--format=@%H", "--name-only", parent).splitlines():
                if line.startswith("@"):
                    if cur:
                        history.append({"sha": cur, "files": files})
                    cur, files = line[1:], []
                elif line.strip():
                    files.append(line.strip())
            if cur:
                history.append({"sha": cur, "files": files})
            history.reverse()
            langs_changed = sorted({(adapter.of(f).name if adapter.of(f) else "?") for f in diff if adapter.is_source(f)})
            rec = {"index": i, "sha": sha, "parent": parent, "history": history,
                   "date": git(repo, "log", "-1", "--format=%cI", sha).strip(),
                   "subject": git(repo, "log", "-1", "--format=%s", sha).strip(),
                   "diff": {f: asdict(d) for f, d in diff.items()}, "pr_tests": changed_tests,
                   "source_languages_changed": langs_changed, "namerts_gt": None, "mutants": [],
                   "log": {"tests_used": 1}}
            target.write_text(json.dumps(rec))
            print(f"[mixed] change {i} {sha[:10]} ({'+'.join(langs_changed)}): recorded", flush=True)
        except Exception as e:  # noqa: BLE001  (one broken commit must not stop the shard)
            print(f"[mixed] change {i} {sha[:10]} FAILED: {type(e).__name__}: {str(e)[:300]}", flush=True)
    print(f"[mixed] shard {i_sh}/{k} finished", flush=True)


if __name__ == "__main__":
    main()
