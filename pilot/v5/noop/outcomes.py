"""Do no-op changes change test outcomes? Study changes x CodeTwin no-op classifier (PREREGISTRATION.md, addition)."""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate as E  # noqa: E402

DATA, CLONES, LIST = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
res = {}
for line in LIST.read_text().splitlines():
    lang, repo = line.split()
    proj = next(iter(DATA.glob(f"single_*__{repo.replace('/', '__')}")), None)
    clone = CLONES / repo.replace("/", "_")
    if proj is None or not clone.exists():
        continue
    blobs = E.Blobs(clone)
    for f in sorted((proj / "commits").glob("*.json")):
        rec = json.loads(f.read_text())
        code = [(d.get("status", "M"), p) for p, d in rec["diff"].items() if E.ext(p) in E.CODE]
        if not code:
            continue
        kinds = []
        for st, p in code:
            if st != "M":
                kinds.append("semantic"); continue
            old, new = blobs.get(f"{rec['parent']}:{p}"), blobs.get(f"{rec['sha']}:{p}")
            kinds.append("missing" if old is None or new is None else E.classify(p, old, new))
        if "missing" in kinds:
            res.setdefault(lang, Counter())["not in clone"] += 1; continue
        if any(k != "noop" for k in kinds):
            res.setdefault(lang, Counter())["behaviour"] += 1; continue
        a, b = proj / "snap" / f"{rec['parent']}.json", proj / "snap" / f"{rec['sha']}.json"
        if not (a.exists() and b.exists()):
            res.setdefault(lang, Counter())["noop, no runs"] += 1; continue
        oa, ob = json.loads(a.read_text())["run"]["outcomes"], json.loads(b.read_text())["run"]["outcomes"]
        both = set(oa) & set(ob)
        changed = sorted(t for t in both if bool(oa[t]) != bool(ob[t]))
        res.setdefault(lang, Counter())["noop, outcome changed" if changed else "noop, same outcomes"] += 1
        if changed:
            print("CHANGED", lang, repo, rec["sha"][:10], changed[:5], flush=True)
    blobs.p.stdin.close(); blobs.p.wait()
print(json.dumps({k: dict(v) for k, v in res.items()}, indent=1))
Path(sys.argv[4]).write_text(json.dumps({k: dict(v) for k, v in res.items()}, indent=1))
