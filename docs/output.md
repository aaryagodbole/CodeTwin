# Output contract (`codetwin select --json`, MCP `verify_change` / `recommend_tests`)

```json
{
  "schema": 1,
  "decision": "proceed",            // "proceed" | "abstain"   (MCP verify_change: "proceed" | "run_more")
  "residual_risk": 0.031,           // estimated chance that a skipped test was affected, for the tests in "selected"
  "risk_before": 0.031,             // the same for the first selection; higher when the decision abstained to a
                                    // broader selection or to every test (null only in decisions stored before 0.3)
  "threshold": 0.42,                // calibrated threshold, or null in budget mode
  "mode": "calibrated",             // "calibrated" | "budget 25%" | "no-source-change"
  "selected": ["tests/test_price.py"],
  "reasons": ["estimated residual risk 3.1% <= target 10%", "src/x.py: dynamic calls (getattr) cannot be followed statically"],
  "extras": {
    "changed_files": {"files": {"src/shop/price.py": 1}, "summary": "1 source files, 1 changed lines"}
  },
  "decision_id": 42                 // id of the stored decision; null when nothing was stored (a clean tree; `run` and `learn` then refuse the older stored decision)
}
```

Rules:

- Built-in sections: `changed_files`, `semantic_noop` (`kind`: noop | annotation | semantic | no-source,
  `sufficient_tests` for no-ops), `change_risk` (`q`, `r_product`, `features`, `triggers`, `above_target`),
  `promise` (`observed`, `ci95`, `alert`) and `changed_symbols` (`symbols`: changed functions, methods and
  classes with `name`, `kind`, `file`, `start`, `end`, `tests_before`; `untested`: those no test executed) and
  `contracts` (`breaking`: each breaking contract change with `consumers` and `tests`; see `docs/contracts.md`) and
  `cross_repo` (`repos`: per connected repository its `consumers`, `tests` and `unknowns`; see `docs/crossrepo.md`) and
  `test_gaps` (`files`: changed lines that ran under no test, with `lines`, `changed_lines`, and enclosing `symbols`) and
  `changed_tests` (`files`: each changed test file with a digest of it; `learn` uses it to notice a test edited again after
  `select`; not uploaded) and
  `freshness` (`commits_behind`: commits since the recorded commit or `null` when unknown, `stale`, `stale_after`;
  see `src/codetwin/report/freshness.py`) and
  `trust` (`signals`: one entry per signal with `signal`, `status` ok | warning | unknown, `text` and `evidence`;
  `warnings` and `unknown` list the signal names; no single score; see `src/codetwin/report/trust.py`, and
  `docs/evaluation.md` for whether more warnings meant more misses in the study).
- A section with `READS_SECTIONS = True` (`trust`) runs after the others and reads their results; the others
  never see each other.
- `extras` holds one object per report section (`src/codetwin/report/<name>.py`). Each has a one-line `summary`;
  the rest is section-specific and documented in the section's module docstring.
- Adding a section or a key is **not** a breaking change. Renaming or removing a top-level key is: bump
  `OUTPUT_SCHEMA` in `selection.py` and update `extensions/vscode/src/cli.ts` in the same pull request.
- Consumers (VS Code, GitHub Action, dashboard) must ignore sections they do not know.
- MCP `verify_change(check_new_tests=true)`, `codetwin explain --new-tests` and `codetwin review --new-tests --format json`
  add a top-level `new_tests` (`codetwin newtests --json` prints it alone):
  `base` and `head` are the base commit and the checked-out commit; `fail_on_base`, `pass_on_base` and `not_loaded` list the change's changed test files by how they ran on the
  base commit with the change's source files put back; `not_loaded` could not be run there (an import of a
  module the change adds, a build that fails there, a timeout, no runner). See `src/codetwin/evidence/new_tests.py`.
- `decision_id` (added in 0.3, not a breaking change) names the stored decision: `codetwin push --decision`
  uploads that decision's base, scores and outcome, and none when the store no longer has a matching decision.
  A file without the key (older versions) is matched against the newest stored decision only.
- The decision is stored with its `risk_before` and `extras` (migration 0005), also for a change that edits only
  tests (`mode`: `no-source-change`), so `codetwin explain`, `run` and `learn` see it. `learn` stores only the
  outcome of such a decision: it does not change calibration.
