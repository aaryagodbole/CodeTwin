# Evaluation notes

Checks of single features on the data of the study. They are exploratory: not pre-registered and not part of the
paper. The results of the study itself are in the [README](../README.md#research-results).

## Report section `trust`: do more warnings mean more misses? (#123)

**No, not reliably.** At the main target (10%), a change whose selection missed an affected test had more warnings than
a change without a miss in 52% of comparisons (AUC 0.52, 95% interval 0.46 to 0.63; 50% is chance). So `trust` lists
its signals and gives no score, and the number of warnings should not be read as one.

| Target | Changes | Missed | AUC of the number of warnings (95% interval) | AUC of `change_risk` alone (95% interval) |
|---|---|---|---|---|
| 5% | 2,521 | 45 | 0.67 (0.59 to 0.83) | 0.84 (0.76 to 0.94) |
| **10%** | 2,521 | 152 | **0.52 (0.46 to 0.63)** | 0.67 (0.60 to 0.73) |
| 20% | 2,521 | 323 | 0.53 (0.47 to 0.60) | 0.64 (0.59 to 0.70) |

Per signal at the 10% target (pooled miss rates; the AUC is averaged over the language groups):

| Signal | Warned on | Missed when it warned | Missed when it did not | AUC (95% interval) |
|---|---|---|---|---|
| `change_risk` | 1,018 | 11.5% | 2.3% | 0.67 (0.60 to 0.73) |
| `unknowns` | 559 | 7.7% | 5.6% | 0.54 (0.49 to 0.59) |
| `changed_symbols` | 1,222 | 4.8% | 7.2% | 0.43 (0.39 to 0.51) |
| `test_gaps` | 1,638 | 5.4% | 7.2% | 0.42 (0.36 to 0.51) |

How to read it:

- Only `change_risk` told changes with a miss from the others at every target.
- Of the 487 changes without any warning, 4 were missed (0.8%), against 7.3% of the changes with at least one. This
  comparison was made after seeing the results, so it is a hint, not a finding.
- `test_gaps` and `changed_symbols` answer another question. They warn that no test ran the changed code, so a green
  run says nothing about it. The outcome here is only whether the selection left out a test that the change affects,
  so this check cannot show whether those two warnings are useful.

**Method.** The rule was written into `scripts/trust_eval.py` before its first run. It uses the test changes of the 97
history projects, the published selection (adaptive calibration, no abstention) and a risk model trained on the other
languages only; the miss rates it gives (1.1%, 4.9% and 10.7%, group averages) equal the published ones. A miss is an
affected test left out of the selection. The AUC is computed within each language group and averaged over the groups;
the intervals come from 2,000 bootstrap samples of projects.

**Limits.** The signals are the nearest measures in the study data, not the output of the section itself (the
definitions are in the script). `weakcheck`, `freshness` and `cross_repo` could not be tested: the study did not run
weakcheck for these changes, recorded every parent commit, and has one repository per change. At the 5% target
there are only 45 misses.

```bash
pip install numpy scikit-learn
# the package: https://doi.org/10.5281/zenodo.24196585
python scripts/trust_eval.py <extracted replication package, version 3> --out docs/trust-evaluation.json
```

## New tests that pass without the change (#124)

`codetwin newtests` reports which new or edited tests pass on the base commit too. What the study measured, on commits
of open-source projects: in 8.5% of the changes that came with tests (average over nine groups, 186 changes), every such
test file also passed without the change. When that happened, those tests killed 66.5% of the seeded faults that some
test killed, against 86.9% when they failed on the base; the difference pointed the same way in 6 of 9 groups (RQ3).

**Tests written by AI assistants: not enough data.** The planned experiment asks how many tests that an assistant adds
over MCP pass on the base. It was not run. It needs pull requests written by an assistant that used CodeTwin over MCP,
with the base commit and the tests kept, and CodeTwin has no such set: decisions do not record who wrote a change, and
`verify_change` does not store its `new_tests` result. The commits of the study do not say which were written with an
assistant either. Until this is measured, CodeTwin makes no claim about tests written by AI assistants.

To run it: collect at least 30 such pull requests over several projects and run `codetwin newtests --json` on each.
Report the share of pull requests in which every changed test file is in `pass_on_base`, next to the 8.5% above, which
counts changes and not files. Report the pull requests with a file in `not_loaded` separately: whether that file checks
the change is not known. Report the result whatever it is.
