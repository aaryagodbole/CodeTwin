"""Study v5, across repositories: when a library changes, which tests of a repository that depends on it are
affected, and what does CodeTwin's cross-repository analysis select?

For a library and one client that depends on it, the client is fixed at its last commit before the cutoff and the
library is replayed through its last N source-changing commits. For every library change (P, X):

  outcomes on P and on X   every test file of the client's test universe runs with the client built against the
                           library at P and at X (the library swapped in by the ecosystem's own mechanism, which is
                           the only per-ecosystem part and is data in PAIRS)
  seeded faults            up to MUTANTS changed library functions get the library adapter's extreme mutant; the
                           client tests that pass on X run against each mutant
  CodeTwin's evidence      codetwin.crossrepo.analysis.analyse on the library at X with the client declared as a
                           connected repository: consumers, tests with their evidence, unknowns (all computed from
                           the change and the client's code, before any client test runs)

Ground truths: tests that pass on P and fail on X (behaviour), and tests that kill a seeded fault (faults).
Everything runs through CodeTwin's language adapters (test runs, static facts, mutants, cross-repository links).

Usage: python crossrepo_collect.py --pair click-flask --commits 40 --shard 0/8 --out data
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mixed_collect as MC  # noqa: E402  (git, sh, make_adapter, pick_commits, CUTOFF)

MUTANTS = 2

PAIRS = {
    "click-flask": {
        "lib": "https://github.com/pallets/click", "client": "https://github.com/pallets/flask",
        "lib_lang": "python", "client_lang": "python", "max_tests": 60,
        "client_setup": [["pip", "install", "-q", "-e", "."]],
        "swap": [("client", ["pip", "install", "-q", "--no-deps", "-e", "{lib}"])],
    },
    "validator-gin": {
        "lib": "https://github.com/go-playground/validator", "client": "https://github.com/gin-gonic/gin",
        "lib_lang": "go", "client_lang": "go", "max_tests": 60,
        "swap": [("client", ["go", "mod", "edit", "-replace", "github.com/go-playground/validator/v10={lib}"]),
                 ("client", ["go", "mod", "tidy"])],
    },
    "yargsparser-yargs": {
        "lib": "https://github.com/yargs/yargs-parser", "client": "https://github.com/yargs/yargs",
        "lib_lang": "javascript", "client_lang": "javascript", "max_tests": 60,
        "lib_setup": [["npm", "ci", "--no-audit", "--no-fund", "--ignore-scripts"]],
        "client_setup": [["npm", "ci", "--no-audit", "--no-fund"]],
        "swap": [("lib", ["npm", "ci", "--no-audit", "--no-fund", "--ignore-scripts"]), ("lib", ["npm", "run", "compile"]),
                 ("client", ["npm", "install", "--no-save", "--no-audit", "--no-fund", "--install-links", "{lib}"])],
    },
    "jackson": {
        "lib": "https://github.com/FasterXML/jackson-core", "client": "https://github.com/FasterXML/jackson-databind",
        "lib_lang": "java", "client_lang": "java", "max_tests": 25,
        "swap": [("lib", ["mvn", "-q", "-B", "install", "-DskipTests", "-Dmaven.javadoc.skip=true",
                          "-Denforcer.skip=true", "-Dgpg.skip=true"])],
        "client_env": {"MAVEN_OPTS": "-Djackson.version.core={libver}"},
    },
    "serde-json": {
        "lib": "https://github.com/serde-rs/serde", "client": "https://github.com/serde-rs/json",
        "lib_lang": "rust", "client_lang": "rust", "max_tests": 60,
        "cargo_patch": ['serde = {{ path = "{lib}/serde" }}', 'serde_derive = {{ path = "{lib}/serde_derive" }}'],
    },
}


def run(cmd, cwd, env=None):
    r = MC.sh(cmd, cwd, timeout=3600) if env is None else __import__("subprocess").run(
        cmd, cwd=cwd, capture_output=True, text=True, timeout=3600, env=env)
    return r.returncode == 0, (r.stdout + r.stderr)[-1200:]


def lib_version(lib: Path) -> str:
    text = (lib / "pom.xml").read_text(encoding="utf-8", errors="replace") if (lib / "pom.xml").exists() else ""
    after = text.split("</parent>", 1)[-1]
    m = re.search(r"<version>([^<]+)</version>", after)
    return m.group(1).strip() if m else ""


class Pair:
    def __init__(self, name, root: Path, timeout: int):
        self.name, self.spec, self.timeout = name, PAIRS[name], timeout
        self.lib, self.client = root / "lib", root / "client"
        self.env = None

    def adapter(self, which):
        repo = self.lib if which == "lib" else self.client
        lang = self.spec[f"{which}_lang"]
        return MC.make_adapter(repo, {"toml": {"project": {"languages": [lang]}}}, self.timeout)

    def fmt(self, s):
        return s.replace("{lib}", str(self.lib)).replace("{libver}", lib_version(self.lib))

    def setup(self):
        for which in ("lib", "client"):
            for cmd in self.spec.get(f"{which}_setup", []):
                ok, tail = run(cmd, self.lib if which == "lib" else self.client)
                print(f"[xrepo] setup {which}: {' '.join(cmd)}: {'ok' if ok else 'FAILED ' + tail}", flush=True)
        if self.spec.get("cargo_patch"):
            cargo = self.client / "Cargo.toml"
            text = cargo.read_text(encoding="utf-8")
            if "[patch.crates-io]" not in text:
                cargo.write_text(text + "\n[patch.crates-io]\n" + "\n".join(self.fmt(x) for x in self.spec["cargo_patch"])
                                 + "\n", encoding="utf-8")

    def swap(self):
        """Build the client against the library's current working tree."""
        for where, cmd in self.spec.get("swap", []):
            ok, tail = run([self.fmt(c) for c in cmd], self.lib if where == "lib" else self.client)
            if not ok:
                print(f"[xrepo] swap step failed: {' '.join(cmd)}: {tail}", flush=True)
                return False
        env = dict(os.environ)
        for k, v in self.spec.get("client_env", {}).items():
            env[k] = self.fmt(v)
        os.environ.update(env)
        return True

    def checkout_lib(self, sha):
        MC.git(self.lib, "checkout", "-q", "-f", sha)
        MC.git(self.lib, "clean", "-q", "-fd")

    def run_client(self, tests):
        a = self.adapter("client")
        return a.run_tests(self.client, tests, self.timeout)


def changed_symbols_and_functions(lib_adapter, diff):
    facts = lib_adapter.facts()
    symbols, functions = set(), []
    for f, d in diff.items():
        if not lib_adapter.is_source(f) or d.get("status") == "D":
            continue
        new = set(d.get("new", []))
        fx = facts.get(f)
        if fx is None:
            continue
        for name, _kind, a, b in getattr(fx, "symbols", []) or []:
            if new & set(range(a, b + 1)):
                symbols.add(name)
        for fn in fx.defs:
            if new & set(range(fn[0], fn[1] + 1)):
                functions.append((f, fn))
    return sorted(symbols), functions


def crossrepo_evidence(pair, changed_symbols, changed_files):
    from codetwin.config import Config
    from codetwin.crossrepo import analysis
    lang = pair.spec["lib_lang"]
    cfg = Config(root=pair.lib, language=lang, source_dirs=["."], tests_dir=".",
                 raw={"project": {"languages": [lang]}, "repos": [{"name": "client", "path": str(pair.client)}]})
    try:
        out = []
        for ri in analysis.analyse(cfg, changed_symbols, changed_files):
            d = ri.to_dict()
            out.append({k: d[k] for k in ("name", "status", "packages", "consumers", "tests", "unknowns")})
        return out
    except Exception as e:  # noqa: BLE001
        return [{"error": f"{type(e).__name__}: {str(e)[:300]}"}]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", required=True, choices=sorted(PAIRS))
    ap.add_argument("--commits", type=int, default=40)
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--out", default="data")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()
    i_sh, k = map(int, args.shard.split("/"))
    root = HERE / "xrepos" / args.pair
    pair = Pair(args.pair, root, args.timeout)
    for which in ("lib", "client"):
        repo = pair.lib if which == "lib" else pair.client
        if not repo.exists():
            repo.parent.mkdir(parents=True, exist_ok=True)
            ok, tail = run(["git", "clone", "-q", pair.spec[which], str(repo)], HERE)
            if not ok:
                sys.exit(tail)
    client_sha = MC.git(pair.client, "rev-list", "-1", f"--before={MC.CUTOFF}", "HEAD").strip()
    MC.git(pair.client, "checkout", "-q", "-f", client_sha)
    pair.setup()
    lib_ad = pair.adapter("lib")
    commits = MC.pick_commits(pair.lib, lib_ad, args.commits)
    changes = list(zip(commits, commits[1:]))
    client_tests = pair.adapter("client").list_tests()
    universe = sorted(sorted(client_tests, key=MC.hkey)[:pair.spec["max_tests"]])
    out = Path(args.out) / f"xrepo_{args.pair}"
    (out / "changes").mkdir(parents=True, exist_ok=True)
    if i_sh == 0:
        (out / "meta.json").write_text(json.dumps({
            "pair": args.pair, "lib": pair.spec["lib"], "client": pair.spec["client"], "client_sha": client_sha,
            "lib_lang": pair.spec["lib_lang"], "client_lang": pair.spec["client_lang"], "changes": changes,
            "client_tests": len(client_tests), "universe": universe, "cutoff": MC.CUTOFF}, indent=1))
    lo, hi = len(changes) * i_sh // k, len(changes) * (i_sh + 1) // k
    if args.smoke:
        lo, hi = (len(changes) - 2, len(changes)) if i_sh == 0 else (0, 0)
    from codetwin.evidence.diff import changed_lines
    for i, (p, x) in enumerate(changes):
        if not lo <= i < hi:
            continue
        target = out / "changes" / f"{i:03d}_{x[:10]}.json"
        if target.exists():
            continue
        try:
            rec = {"index": i, "parent": p, "sha": x, "date": MC.git(pair.lib, "log", "-1", "--format=%cI", x).strip()}
            pair.checkout_lib(p)
            rec["swap_ok_parent"] = pair.swap()
            res_p = pair.run_client(universe)
            pair.checkout_lib(x)
            rec["swap_ok_new"] = pair.swap()
            res_x = pair.run_client(universe)
            rec["outcomes_parent"], rec["outcomes_new"] = res_p, res_x
            rec["behaviour_gt"] = sorted(t for t in universe if res_p.get(t) is True and res_x.get(t) is False)
            diff = {f: asdict(d) for f, d in changed_lines(pair.lib, p, x, lib_ad.extensions).items()}
            rec["diff"] = diff
            lib_ad = pair.adapter("lib")
            symbols, functions = changed_symbols_and_functions(lib_ad, diff)
            rec["changed_symbols"] = symbols
            rec["crossrepo"] = crossrepo_evidence(pair, symbols, sorted(f for f in diff if lib_ad.is_source(f)))
            passing = sorted(t for t in universe if res_x.get(t) is True)
            if not passing:
                rl = pair.client / ".codetwin" / "runner.log"
                tail = rl.read_text(errors="replace")[-2500:] if rl.exists() else "(no runner.log)"
                print("[xrepo] no client test passed; runner output:\n" +
                      "\n".join("[runner] " + x for x in tail.splitlines()[-30:]), flush=True)
            random.Random(int(x[:8], 16)).shuffle(functions)
            muts = []
            for f, fn in functions[:MUTANTS]:
                m = {"file": f, "function": fn, "killers": []}
                path = pair.lib / f
                text = path.read_text(encoding="utf-8")
                mutated = lib_ad.extreme_mutant(text, fn, f)
                if not mutated or mutated == text or not passing:
                    m["status"] = "no_mutant" if not mutated or mutated == text else "no_passing_tests"
                else:
                    try:
                        path.write_text(mutated, encoding="utf-8")
                        if pair.swap():
                            r = pair.run_client(passing)
                            m["killers"] = sorted(t for t, v in r.items() if v is False)
                            m["status"] = "killed" if m["killers"] else "survived"
                        else:
                            m["status"] = "build_failed"
                    finally:
                        MC.git(pair.lib, "checkout", "-q", "-f", "--", f)
                muts.append(m)
            rec["mutants"] = muts
            rec["fault_gt"] = sorted({t for m in muts for t in m["killers"]})
            target.write_text(json.dumps(rec))
            n_cr = sum(len(r.get("tests", {})) for r in rec["crossrepo"])
            print(f"[xrepo] change {i} {x[:10]}: behaviour {len(rec['behaviour_gt'])}, faults {len(rec['fault_gt'])} "
                  f"({[m['status'] for m in muts]}), codetwin selects {n_cr}, passing {len(passing)}/{len(universe)}",
                  flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[xrepo] change {i} {x[:10]} FAILED: {type(e).__name__}: {str(e)[:300]}", flush=True)
    print(f"[xrepo] shard {i_sh}/{k} finished", flush=True)


if __name__ == "__main__":
    main()
