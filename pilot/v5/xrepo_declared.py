"""Study v5, RQ4 (exploratory): rerun CodeTwin's cross-repository analysis with the library's package names declared.

In two pairs the analysis found no package name it could match in the client and selected no client test (it said
so in its unknowns): serde's repository is a Cargo workspace without a root package, and esbuild's detected name is
its Go module path, while its JavaScript client imports the npm package. The analysis asks the user to declare the
names ([crossrepo] packages, or packages in the [[repos]] entry). This script does that and nothing else: same
client commit, same changed symbols and files of every library change, same pinned CodeTwin. It is static analysis
only; no test is run. The collected ground truth (fault_gt, behaviour_gt) is reused unchanged.

Usage: python xrepo_declared.py DATA_DIR/xrepo_<pair> CLIENT_CHECKOUT OUT_DIR pkg [pkg ...]
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from codetwin.config import Config
from codetwin.crossrepo import analysis


def main():
    src, client, out, packages = Path(sys.argv[1]), Path(sys.argv[2]).resolve(), Path(sys.argv[3]), sys.argv[4:]
    meta = json.load(open(src / "meta.json"))
    lang = meta["lib_lang"]
    dest = out / src.name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    lib = Path(tempfile.mkdtemp())          # the library tree is not read when the packages are declared
    cfg = Config(root=lib, language=lang, source_dirs=["."], tests_dir=".",
                 raw={"project": {"languages": [lang]},
                      "repos": [{"name": "client", "path": str(client), "packages": packages}]})
    n_sel = []
    for f in sorted((dest / "changes").glob("*.json")):
        rec = json.load(open(f))
        files = sorted(rec.get("diff", {}) or [])
        res = []
        for ri in analysis.analyse(cfg, rec.get("changed_symbols", []), files):
            d = ri.to_dict()
            res.append({k: d[k] for k in ("name", "status", "packages", "consumers", "tests", "unknowns")})
        rec["crossrepo"] = res
        rec["crossrepo_packages_declared"] = packages
        json.dump(rec, open(f, "w"))
        n_sel.append(sum(len(r.get("tests", {})) for r in res))
    print(f"{src.name}: {len(n_sel)} changes, client tests selected per change min {min(n_sel)} max {max(n_sel)}")
    print("unknowns of last change:", res[0]["unknowns"] if res else None)


if __name__ == "__main__":
    main()
