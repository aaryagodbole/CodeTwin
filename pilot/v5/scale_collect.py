"""Study v5, scaled sample: the projects chosen by sample_projects.py (sample_projects.json), recorded with the
collector of mixed_collect.py. Kept in its own file so that the earlier collection is not restarted.

Languages come from the sample: single-language projects get their language, mixed-language candidates the
two language families that have at least 20 test files. Dependencies are installed from the lock files found in
the repository (root and two folder levels down), so nothing here is specific to one project.

Usage: python scale_collect.py --project go:owner/repo --commits 50 --shard 0/8 --out data
       python scale_collect.py --list            (prints the project keys, one per line)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mixed_collect as MC  # noqa: E402

SAMPLE = json.loads((HERE / "sample_projects.json").read_text())
LANG_OF = {"Go": "go", "TypeScript": "javascript", "JavaScript": "javascript", "Rust": "rust", "Java": "java",
           "Kotlin": "kotlin", "PHP": "php", "C#": "csharp", "Ruby": "ruby"}
FAMILY_LANG = {"python": "python", "js/ts": "javascript", "go": "go", "rust": "rust", "java": "java",
               "kotlin": "kotlin", "php": "php", "csharp": "csharp", "ruby": "ruby"}
# "preset" keeps the dotnet runner's per-test variables ({test_class}) for the custom command; without it the
# first run (spectre.console) failed every change with KeyError 'test_class'
DOTNET = {"preset": "dotnet", "test_command":"dotnet-coverage collect -f cobertura -o {cov_dir}/coverage.cobertura.xml "
                          "\"dotnet test --nologo --filter FullyQualifiedName~{test_class}\""}
LOCKS = [("pnpm-lock.yaml", ["pnpm", "install", "--frozen-lockfile"]),
         ("yarn.lock", ["yarn", "install"]),
         ("package-lock.json", ["npm", "ci", "--no-audit", "--no-fund"]),
         ("composer.lock", ["composer", "install", "--no-interaction", "--no-progress"]),
         ("composer.json", ["composer", "install", "--no-interaction", "--no-progress"]),
         ("Gemfile", ["bundle", "install", "--jobs", "4"]),
         ("requirements.txt", ["pip", "install", "-q", "-r", "requirements.txt"]),
         ("pyproject.toml", ["pip", "install", "-q", "-e", "."])]
PER_LANGUAGE = 8
MIXED_MAX = 10


def projects():
    out = {}
    for lang, info in SAMPLE["languages"].items():
        for repo in info["sample"][:PER_LANGUAGE]:
            key = f"{lang.lower().replace('#', 'sharp')}:{repo}"
            out[key] = {"repo": repo, "languages": [LANG_OF[lang]], "group": lang}
    mixed = sorted(SAMPLE.get("mixed", {}).items(), key=lambda kv: -sum(kv[1].values()))
    for repo, fams in mixed[:MIXED_MAX]:
        langs = sorted({FAMILY_LANG[f] for f in fams})
        if len(langs) >= 2:
            out[f"mixed:{repo}"] = {"repo": repo, "languages": langs, "group": "mixed"}
    return out


def installs_for(repo_dir: Path):
    found, seen = [], set()
    for depth in ("", "*/", "*/*/"):
        for lock, cmd in LOCKS:
            for p in sorted(repo_dir.glob(f"{depth}{lock}")):
                folder = p.parent.relative_to(repo_dir).as_posix() or "."
                if "node_modules" in folder or "vendor" in folder or (folder, cmd[0]) in seen:
                    continue
                if lock == "composer.json" and (p.parent / "composer.lock").exists():
                    continue
                seen.add((folder, cmd[0]))
                found.append((f"{folder}/{lock}" if folder != "." else lock, cmd, folder))
    return found


def register(key: str):
    p = projects()[key]
    name = key.replace(":", "__").replace("/", "__")
    toml = {"project": {"languages": p["languages"]}}
    if "csharp" in p["languages"]:
        toml["runner"] = dict(DOTNET)
    MC.PROJECTS[name] = {"url": f"https://github.com/{p['repo']}", "toml": toml, "installs": [],
                         "kind": "mixed" if p["group"] == "mixed" else "single"}
    return name


def main():
    if "--list" in sys.argv:
        print("\n".join(projects()))
        return
    i = sys.argv.index("--project")
    key = sys.argv[i + 1]
    name = register(key)
    sys.argv[i + 1] = name
    repo = HERE / "repos" / name
    if not repo.exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        MC.sh(["git", "clone", "-q", MC.PROJECTS[name]["url"], str(repo)], HERE)
    MC.PROJECTS[name]["installs"] = installs_for(repo)
    print(f"[scale] {key}: languages {projects()[key]['languages']}, installs {MC.PROJECTS[name]['installs']}", flush=True)
    MC.main()


if __name__ == "__main__":
    main()
