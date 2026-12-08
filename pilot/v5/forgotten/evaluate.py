"""Leave-one-out evaluation of co-change (forgotten-change) hints; settings fixed in PREREGISTRATION.md."""
from __future__ import annotations

import json
import random
import subprocess
import sys
from collections import Counter, deque
from pathlib import Path

CODE = {".py", ".go", ".java", ".kt", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".rs", ".php", ".rb", ".cs"}
HISTORY, EVAL, MAX_FILES, MIN_SHARED, MIN_CONF, PER_FILE = 2000, 1000, 30, 3, 0.5, 3


def ext(p: str) -> str:
    i = p.rfind(".")
    return p[i:] if i > p.rfind("/") else ""


def commits(repo: Path) -> list[set[str]]:
    """Files of each non-merge commit, oldest first; commits over MAX_FILES dropped."""
    out = subprocess.run(["git", "-C", str(repo), "log", "--no-merges", "--no-renames", "-z", "--name-only", "--format=%x1e"],
                         capture_output=True, text=True, check=True).stdout
    cs = [{p.strip("\n") for p in c.split("\0") if p.strip("\n")} for c in out.split("\x1e")]
    return [c for c in cs if c and len(c) <= MAX_FILES][::-1]


class Window:
    """Co-change counts over the last HISTORY commits."""
    def __init__(self):
        self.q: deque[set[str]] = deque()
        self.n: Counter = Counter()
        self.pair: dict[str, Counter] = {}

    def add(self, c: set[str]) -> None:
        self.q.append(c)
        self._count(c, +1)
        if len(self.q) > HISTORY:
            self._count(self.q.popleft(), -1)

    def _count(self, c: set[str], d: int) -> None:
        for a in c:
            self.n[a] += d
            row = self.pair.setdefault(a, Counter())
            for b in c:
                if b != a:
                    row[b] += d

    def hints(self, query: set[str]) -> set[str]:
        out: set[str] = set()
        for a in query:
            if self.n[a] <= 0:
                continue
            found = [(b, k) for b, k in self.pair.get(a, {}).items()
                     if k >= MIN_SHARED and b not in query and ext(b) == ext(a) and k / self.n[a] >= MIN_CONF]
            found.sort(key=lambda x: (-x[1] / self.n[a], -x[1], x[0]))
            out |= {b for b, _ in found[:PER_FILE]}
        return out

    def popular(self, query: set[str], e: str) -> set[str]:
        top = [f for f, k in self.n.most_common() if k > 0 and ext(f) == e and f not in query]
        return set(top[:PER_FILE])


def evaluate(repo: Path) -> dict:
    cs = commits(repo)
    w = Window()
    start = max(0, len(cs) - EVAL - HISTORY)
    for c in cs[start:len(cs) - EVAL]:
        w.add(c)
    per_commit = []
    for c in cs[-EVAL:] if len(cs) > HISTORY // 4 else []:
        groups: dict[str, set[str]] = {}
        for f in c:
            if ext(f) in CODE:
                groups.setdefault(ext(f), set()).add(f)
        groups = {e: g for e, g in groups.items() if len(g) >= 2}
        if groups:
            rec = {"queries": 0, "fired": 0, "hits": 0, "hints": 0, "b_hits": 0, "b_hints": 0,
                   "noise": bool(w.hints({f for g in groups.values() for f in g}))}
            for e, g in groups.items():
                for f in sorted(g):
                    q = g - {f}
                    h = w.hints(q)
                    b = w.popular(q, e)
                    rec["queries"] += 1
                    rec["fired"] += bool(h)
                    rec["hits"] += f in h
                    rec["hints"] += len(h)
                    rec["b_hits"] += f in b
                    rec["b_hints"] += len(b)
            per_commit.append(rec)
        w.add(c)
    return {"commits_total": len(cs), "evaluated": len(per_commit), "per_commit": per_commit}


def summary(recs: list[dict]) -> dict:
    s = Counter()
    for r in recs:
        for k, v in r.items():
            s[k] += v
    q = s["queries"] or 1
    return {"commits": len(recs), "queries": s["queries"], "recall": s["hits"] / q,
            "precision": s["hits"] / s["hints"] if s["hints"] else None, "fire_rate": s["fired"] / q,
            "noise": s["noise"] / len(recs) if recs else None, "base_recall": s["b_hits"] / q,
            "base_precision": s["b_hits"] / s["b_hints"] if s["b_hints"] else None}


def boot(recs: list[dict], key: str, n: int = 2000, seed: int = 1) -> list[float] | None:
    if not recs:
        return None
    rnd, vals = random.Random(seed), []
    for _ in range(n):
        v = summary([recs[rnd.randrange(len(recs))] for _ in recs])[key]
        if v is not None:
            vals.append(v)
    vals.sort()
    return [vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]] if vals else None


if __name__ == "__main__":
    # usage: evaluate.py OUT.json lang=path [lang=path ...]
    out, res = Path(sys.argv[1]), {}
    for arg in sys.argv[2:]:
        lang, path = arg.split("=", 1)
        r = evaluate(Path(path))
        res.setdefault(lang, {})[Path(path).name] = r
        print(lang, Path(path).name, r["commits_total"], "commits,", r["evaluated"], "evaluated", flush=True)
    report = {"groups": {}, "projects": {}}
    for lang, projs in res.items():
        recs = [x for p in projs.values() for x in p["per_commit"]]
        g = summary(recs)
        g["recall_ci"], g["precision_ci"] = boot(recs, "recall"), boot(recs, "precision")
        report["groups"][lang] = g
        for name, p in projs.items():
            report["projects"][f"{lang}/{name}"] = {**summary(p["per_commit"]), "commits_total": p["commits_total"]}
    keys = ["recall", "precision", "noise", "base_recall", "base_precision"]
    gs = [g for g in report["groups"].values() if g["commits"]]
    report["macro"] = {k: sum(g[k] for g in gs if g[k] is not None) / max(1, sum(g[k] is not None for g in gs))
                       for k in keys}
    out.write_text(json.dumps(report, indent=1))
    print(json.dumps({"macro": report["macro"], "groups": {k: {kk: (round(v, 3) if isinstance(v, float) else v)
          for kk, v in g.items() if kk in keys + ["commits", "queries"]} for k, g in report["groups"].items()}}, indent=1))
