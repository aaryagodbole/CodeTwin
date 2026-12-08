"""Analysis B (promise monitor) on the long multi-language histories of run 48024835298 (third correction in
PREREGISTRATION.md). The monitor itself is evaluate.promise, unchanged."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate as E  # noqa: E402

data, group, _ = E.M.load_sources(None, sys.argv[1], None)
sizes = {g: sum(1 for p in data if group[p] == g) for g in sorted(set(group.values()))}
print("projects per group", sizes, flush=True)
cases = E.promise(data, group)
br = [c for c in cases if c["broken"]]; ok = [c for c in cases if not c["broken"]]
det = [c for c in br if c["alert"]]
delays = sorted(c["alert"] - c["onset"] for c in det if c["onset"])
per_group = {}
for g in sorted(set(c["group"] for c in cases)):
    gc = [c for c in cases if c["group"] == g]
    per_group[g] = {"cases": len(gc), "broken": sum(c["broken"] for c in gc),
                    "detected": sum(1 for c in gc if c["broken"] and c["alert"]),
                    "false_alarms": sum(1 for c in gc if not c["broken"] and c["alert"])}
summ = {"projects": len(data), "groups": len(sizes), "cases": len(cases), "broken": len(br), "detected": len(det),
        "not_broken": len(ok), "false_alarms": sum(1 for c in ok if c["alert"]), "delays": delays,
        "projects_per_group": sizes, "per_group": per_group}
print(summ, flush=True)
Path(sys.argv[2]).write_text(json.dumps({"summary": summ, "cases": cases}, indent=1))
