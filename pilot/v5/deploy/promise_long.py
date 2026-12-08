"""Analysis B (promise monitor) on the long Python histories, per the deviation recorded in PREREGISTRATION.md."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate as E  # noqa: E402

data, group, _ = E.M.load_sources(sys.argv[1], sys.argv[2], None)
print({g: sum(1 for p in data if group[p] == g) for g in sorted(set(group.values()))}, flush=True)
cases = [c for c in E.promise(data, group) if c["group"] == "python"]
br = [c for c in cases if c["broken"]]; ok = [c for c in cases if not c["broken"]]
det = [c for c in br if c["alert"]]
delays = sorted(c["alert"] - c["onset"] for c in det if c["onset"])
summ = {"cases": len(cases), "broken": len(br), "detected": len(det), "not_broken": len(ok),
        "false_alarms": sum(1 for c in ok if c["alert"]), "delays": delays}
print(summ, flush=True)
print([(c["project"], c["alpha"], c["n"], round(c["rate"], 3), c["broken"], c["alert"], c["onset"]) for c in cases], flush=True)
Path(sys.argv[3]).write_text(json.dumps({"summary": summ, "cases": cases}, indent=1))
