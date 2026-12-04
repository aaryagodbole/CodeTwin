"""Study v5: a fixed, written rule for choosing the single-language projects, so that the sample is not hand-picked.

For each language, GitHub's search API lists repositories with at least MIN_STARS stars whose primary language is
that language, sorted by stars. A candidate is kept when all of these hold (checked from repository metadata and
the file tree only; no code is run here):

  * not archived, not a fork, pushed after ACTIVE_SINCE, at least MIN_COMMITS commits on the default branch in the
    six months before the cutoff
  * at most MAX_SIZE_KB of repository data, so that its history and test suite fit a CI job
  * the build file of the language's usual tool chain is at the repository root
  * at least MIN_TESTS test files that the CodeTwin adapter of the language recognises
  * tests that run on a Linux CI runner without external services: no compose file at the root, not a Rails or
    Laravel application with a database, no desktop or mobile UI (XAML, Android)
  * not one of the projects already in the study
Repositories with at least MIN_TESTS test files in two language families are recorded as mixed-language
candidates.

The first PER_LANGUAGE kept candidates per language, in star order, form the sample. Every candidate and the
reason it was dropped are written to sample_projects.json, so the paper can report the funnel.

Usage: python sample_projects.py [--per-language 5] [--out sample_projects.json]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess

CUTOFF = "2026-11-10T00:00:00Z"
SINCE = "2026-05-10T00:00:00Z"
ACTIVE_SINCE = "2026-08-10"
MIN_STARS, MIN_COMMITS, MIN_TESTS = 1000, 20, 20
MAX_SIZE_KB = 150_000          # repositories whose history and suite fit a CI job

LANGS = {
    # search name: (build files at the root, test file pattern)
    "Go": (["go.mod"], r"_test\.go$"),
    "TypeScript": (["package.json"], r"\.(test|spec)\.(ts|tsx|mts|cts)$"),
    "JavaScript": (["package.json"], r"\.(test|spec)\.(js|jsx|mjs|cjs)$"),
    "Rust": (["Cargo.toml"], r"(^|/)tests/[^/]+\.rs$"),
    "Java": (["pom.xml", "build.gradle", "build.gradle.kts"], r"src/test/.*Test\.java$"),
    "PHP": (["composer.json"], r"tests?/.*Test\.php$"),
    "C#": ([".sln", ".slnx", ".csproj"], r"[Tt]ests?/.*\.cs$"),
    "Ruby": (["Gemfile"], r"(_spec|_test)\.rb$|(^|/)test_[^/]*\.rb$"),
    "Kotlin": (["build.gradle.kts", "build.gradle", "pom.xml"], r"src/test/.*Test\.kt$"),
}
# test-file patterns of every language family, to find repositories that test two languages (mixed sample)
FAMILIES = {"python": r"(^|/)test_[^/]*\.py$|_test\.py$", "js/ts": r"\.(test|spec)\.(ts|tsx|js|jsx|mjs|cjs)$",
            "go": r"_test\.go$", "rust": r"(^|/)tests/[^/]+\.rs$", "java": r"src/test/.*Test\.java$",
            "kotlin": r"src/test/.*Test\.kt$", "php": r"tests?/.*Test\.php$", "csharp": r"[Tt]ests?/.*\.cs$",
            "ruby": r"(_spec|_test)\.rb$"}
ALREADY = {"gin-gonic/gin", "labstack/echo", "unjs/h3", "axios/axios", "serde-rs/json", "rust-lang/regex",
           "fasterxml/jackson-core", "google/gson", "ruby/rake", "briannesbitt/carbon",
           "spectreconsole/spectre.console", "mitmproxy/mitmproxy", "locustio/locust", "authelia/authelia",
           "navidrome/navidrome", "mlflow/mlflow"}


def gh(*args):
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=120)
    return r.stdout if r.returncode == 0 else None


def commits_in_window(repo, branch):
    out = subprocess.run(["gh", "api", "-i", f"repos/{repo}/commits?sha={branch}&since={SINCE}&until={CUTOFF}&per_page=1"],
                         capture_output=True, text=True, timeout=120).stdout
    m = re.search(r'page=(\d+)>; rel="last"', out)
    return int(m.group(1)) if m else (1 if '"sha"' in out else 0)


MIXED: dict = {}


def check(repo, lang):
    meta = json.loads(gh(f"repos/{repo}") or "{}")
    if not meta:
        return "metadata unavailable"
    if meta.get("archived") or meta.get("fork"):
        return "archived or fork"
    if (meta.get("pushed_at") or "") < ACTIVE_SINCE:
        return "not active"
    if meta.get("size", 0) > MAX_SIZE_KB:
        return f"repository larger than {MAX_SIZE_KB // 1000} MB"
    br = meta["default_branch"]
    n = commits_in_window(repo, br)
    if n < MIN_COMMITS:
        return f"{n} commits in the six months before the cutoff"
    tree = json.loads(gh(f"repos/{repo}/git/trees/{br}?recursive=1") or "{}").get("tree", [])
    paths = [t["path"] for t in tree]
    builds, test_rx = LANGS[lang]
    root = {p for p in paths if "/" not in p}
    if not any(b in root or any(p.endswith(b) for p in root) for b in builds):
        return "no build file of the language at the root"
    if any(re.match(r"(docker-)?compose[^/]*\.ya?ml$", p) for p in root):
        return "needs services (compose file at the root)"
    if "artisan" in root or "config/database.yml" in paths:
        return "web application with a database"
    if any(p.endswith(".xaml") or p.endswith("AndroidManifest.xml") for p in paths):
        return "desktop or mobile UI (XAML or Android)"
    clean = [p for p in paths if "node_modules/" not in p and "/vendor/" not in p]
    fam = {f: sum(1 for p in clean if re.search(rx, p)) for f, rx in FAMILIES.items()}
    MIXED[repo] = {f: n for f, n in fam.items() if n >= MIN_TESTS}
    tests = [p for p in clean if re.search(test_rx, p)]
    if len(tests) < MIN_TESTS:
        return f"{len(tests)} test files"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-language", type=int, default=5)
    ap.add_argument("--candidates", type=int, default=100)
    ap.add_argument("--out", default="sample_projects.json")
    a = ap.parse_args()
    report = {"rule": {"min_stars": MIN_STARS, "min_commits_6mo": MIN_COMMITS, "min_tests": MIN_TESTS,
                       "active_since": ACTIVE_SINCE, "max_size_kb": MAX_SIZE_KB, "cutoff": CUTOFF, "per_language": a.per_language}, "languages": {}}
    for lang in LANGS:
        q = f"language:{lang} stars:>={MIN_STARS} archived:false fork:false pushed:>={ACTIVE_SINCE}"
        res = json.loads(gh("-X", "GET", "search/repositories", "-f", f"q={q}", "-f", "sort=stars", "-f", "order=desc",
                            "-f", f"per_page={min(a.candidates, 100)}") or "{}")
        cands = [r["full_name"] for r in res.get("items", [])]
        kept, seen = [], []
        for repo in cands:
            if repo.lower() in ALREADY:
                seen.append({"repo": repo, "dropped": "already in the study"})
                continue
            if len(kept) >= a.per_language:
                break
            why = check(repo, lang)
            seen.append({"repo": repo, "dropped": why})
            if why is None:
                kept.append(repo)
            print(f"{lang:10s} {repo:45s} {'KEEP' if why is None else why}", flush=True)
        report["languages"][lang] = {"query": q, "candidates_checked": seen, "sample": kept}
    report["mixed"] = {r: f for r, f in MIXED.items() if len(f) >= 2}
    with open(a.out, "w") as f:
        json.dump(report, f, indent=1)
    print("wrote", a.out)


if __name__ == "__main__":
    main()
