"""Share of semantic no-op commits per language group; protocol in PREREGISTRATION.md (uses CodeTwin's classifiers)."""
from __future__ import annotations

import importlib
import json
import pkgutil
import random
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import codetwin.lang.specs as specs_pkg
from codetwin.evidence.noop import classify_source as py_classify
from codetwin.lang.generic import Generic

N = 1000
SPEC_BY_EXT = {}
for m in pkgutil.iter_modules(specs_pkg.__path__):
    if m.name.startswith("_"):
        continue
    spec = getattr(importlib.import_module(f"codetwin.lang.specs.{m.name}"), "SPEC", None)
    if spec is not None and spec.name != "python":
        for ext in spec.grammars:
            SPEC_BY_EXT.setdefault(ext, spec)
CODE = {".py", *SPEC_BY_EXT} & {".py", ".go", ".java", ".kt", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".rs", ".php", ".rb", ".cs"}


def ext(p: str) -> str:
    i = p.rfind(".")
    return p[i:] if i > p.rfind("/") else ""


def classify(path: str, old: str, new: str) -> str:
    e = ext(path)
    if e == ".py":
        return py_classify(old, new)
    spec = SPEC_BY_EXT[e]
    fake = SimpleNamespace(spec=spec, grammar=lambda p, s=spec: next((g for x, g in s.grammars.items() if p.endswith(x)), None))
    a, b = Generic._tokens(fake, path, old, False), Generic._tokens(fake, path, new, False)
    if a is None or b is None:
        return "unparsable"
    if a == b:
        return "noop"
    if spec.annotation_types and Generic._tokens(fake, path, old, True) == Generic._tokens(fake, path, new, True):
        return "annotation"
    return "semantic"


class Blobs:
    def __init__(self, repo: Path):
        self.p = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE)

    def get(self, spec: str) -> str | None:
        self.p.stdin.write((spec + "\n").encode()); self.p.stdin.flush()
        head = self.p.stdout.readline().decode().split()
        if len(head) < 3 or head[1] != "blob":
            return None
        data = self.p.stdout.read(int(head[2])); self.p.stdout.read(1)
        return data.decode("utf-8", errors="replace")


def evaluate(repo: Path) -> list[str]:
    out = subprocess.run(["git", "-C", str(repo), "log", "--no-merges", "--no-renames", "-n", str(N), "--name-status",
                          "--format=%x1e%H %P"], capture_output=True, text=True, check=True).stdout
    blobs, kinds = Blobs(repo), []
    for block in out.split("\x1e")[1:]:
        lines = block.strip("\n").splitlines()
        if not lines:
            continue
        shas = lines[0].split()
        if len(shas) < 2:                   # root commit, or parent beyond the shallow history
            continue
        sha, parent = shas[0], shas[1]
        files = [ln.split("\t") for ln in lines[1:] if "\t" in ln]
        code = [(st[0], p[-1]) for st, *p in ((f[0], *f[1:]) for f in files) if ext(p[-1]) in CODE]
        if not code:
            continue
        res = []
        for st, path in code:
            if st != "M":
                res.append("semantic"); continue
            old, new = blobs.get(f"{parent}:{path}"), blobs.get(f"{sha}:{path}")
            res.append("unparsable" if old is None or new is None else classify(path, old, new))
        if "semantic" in res:
            kinds.append("semantic")
        elif "unparsable" in res:
            kinds.append("unparsable")
        elif "annotation" in res:
            kinds.append("annotation")
        else:
            kinds.append("noop")
    blobs.p.stdin.close(); blobs.p.wait()
    return kinds


def shares(ks: list[str]) -> dict:
    c, n = Counter(ks), max(1, len(ks))
    return {"commits": len(ks), "noop": c["noop"] / n, "annotation": c["annotation"] / n, "unparsable": c["unparsable"] / n}


def ci(ks: list[str], key: str, n: int = 2000) -> list[float]:
    rnd = random.Random(1)
    v = sorted(shares([ks[rnd.randrange(len(ks))] for _ in ks])[key] for _ in range(n))
    return [v[int(0.025 * n)], v[int(0.975 * n) - 1]]


if __name__ == "__main__":
    res: dict[str, dict[str, list[str]]] = {}
    for arg in sys.argv[2:]:
        lang, path = arg.split("=", 1)
        ks = evaluate(Path(path))
        res.setdefault(lang, {})[Path(path).name] = ks
        print(lang, Path(path).name, shares(ks), flush=True)
    rep = {"groups": {}, "projects": {}}
    for lang, projs in res.items():
        ks = [k for v in projs.values() for k in v]
        g = shares(ks); g["noop_ci"] = ci(ks, "noop") if ks else None
        rep["groups"][lang] = g
        for name, v in projs.items():
            rep["projects"][f"{lang}/{name}"] = shares(v)
    gs = list(rep["groups"].values())
    rep["macro"] = {k: sum(g[k] for g in gs) / len(gs) for k in ("noop", "annotation", "unparsable")}
    Path(sys.argv[1]).write_text(json.dumps(rep, indent=1))
    print(json.dumps({"macro": rep["macro"], "groups": {k: {kk: round(vv, 3) if isinstance(vv, float) else vv
          for kk, vv in g.items()} for k, g in rep["groups"].items()}}, indent=1))
