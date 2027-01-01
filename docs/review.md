# Pull-request review (`codetwin review`)

`codetwin review` reviews a change like a reviewer who has read the test evidence: it posts one summary comment
on the pull request and inline comments on the lines that need attention. Tools such as CodeRabbit ask a
language model to read the diff. CodeTwin starts from facts it measured: which tests ran each line before the
change, how much risk skipping tests leaves, which calls cannot be followed, which contracts and connected
repositories are affected. A language model can add advisory comments on top (`--llm`), but it never decides.

```bash
codetwin review                               # Markdown summary on standard output
codetwin review --format json                 # the Review as JSON (schema below)
codetwin review --format sarif -o r.sarif     # SARIF 2.1.0, for GitHub code scanning and other tools
codetwin review --decision d.json             # reuse `codetwin select --json` output instead of selecting again
codetwin review --new-tests                   # also run the new or edited tests on the base commit (runs tests)
codetwin review --llm                         # add advisory comments from Groq/Gemini ([llm], docs/llm.md)
codetwin review --only untested_change,contracts --skip blind_spots
codetwin review --fail-on-blocking            # exit 1 on abstention or a high/critical evidence finding
codetwin review --post-github                 # in GitHub Actions: post/update the comments (needs GITHUB_TOKEN)
```

## How it works

```
codetwin select  ─►  decision (selected tests, residual risk, report sections)
                         │
knowledge graph ─────────┤   files, symbols, tests and typed evidence edges of the recorded commit (codetwin.kg)
                         ▼
          review/analyzers/<name>.py  (auto-discovered, one file each)  ─►  Findings
                         ▼
          de-duplicate (fingerprint) ─► sort by severity ─► Review
                         ▼
     render: markdown (summary comment) · github (inline review) · sarif · json
```

## Rules

Every finding names a rule. Ids are stable: never renumber or reuse one (`src/codetwin/review/rules.py`).

| Rule | Analyzer | Severity | Raised when |
|---|---|---|---|
| CT001 | `residual_risk` | high | the calibrated selection abstained: skipping tests is not safe enough at the target α |
| CT002 | `untested_change` | medium | a changed function, method or class was executed by no test on the recorded commit |
| CT003 | `blind_spots` | low | the changed file has dynamic calls whose targets cannot be followed statically |
| CT004 | `contracts` | high (medium if no consumer found) | an OpenAPI / JSON-schema change is breaking |
| CT005 | `cross_repo` | medium (low if only unknowns) | a connected repository uses a symbol the change modifies |
| CT006 | `blind_spots` | medium | a changed file has no recorded evidence (new or unparsed) |
| CT008 | `forgotten_change` | low | a file that changed in at least half (and at least 3) of the commits that changed a changed file is not in this change |
| CT009 | `dependency_guard` (needs `registry = true`) | medium (low if only the version is new) | an added npm or Python package is not on the registry, was published days ago, or is one typo from a popular name |
| CT100 | `llm_review` (off by default) | at most medium | a language model's comment on a line in the diff |

A review is **blocking** when CodeTwin abstained or an evidence finding is high or critical. LLM findings
never make a review blocking, are capped at medium, and are dropped when they point outside the diff hunks.

A decision passed with `--decision` is checked first: it must be a `select --json` output, and it must have
been computed against the same recorded commit the review compares with. In GitHub Actions, a failed post
(for example a read-only token on a fork or Dependabot pull request) prints a warning; the SARIF file is
already written and the selected tests still run.

**What the decision covers.** A pull request is reviewed from its merge-base, but its tests were selected for the
changes since the recorded commit. When the two differ (an earlier commit of the same pull request was recorded, or
the recording is older than the pull request), the Notes say which files that concerns, and for a file changed before
the recorded commit the table says how many tests ran it when that commit was recorded.

**New tests on the base commit.** `--new-tests` adds a section that lists the new or
edited test files by how they ran on the base commit. One that passes there too checks behaviour that already
existed, not this change. One that did not compile or load there is listed as not run, because no assertion of it
failed. It is information, not a finding, and never makes a review blocking. These tests are the pull request's own
code, so they must not run in the job that posts the review: with `--post-github`, run
`codetwin newtests --json > new-tests.json` in another job and pass `--new-tests new-tests.json` (Action input
`new-tests: new-tests.json`, [example below](#new-tests-in-github-actions)). The file must be about the same base
commit, checked-out commit and test files as the review; otherwise the Notes say why the section is missing.

## In GitHub Actions

```yaml
on: pull_request
permissions:
  contents: read
  pull-requests: write        # post the summary and inline comments
  security-events: write      # only if you upload SARIF
jobs:
  codetwin:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with: { fetch-depth: 0 }
      - uses: actions/setup-python@v7
        with: { python-version: "3.12" }
      - run: pip install -e ".[test]"         # your project's own test dependencies
      - id: codetwin
        uses: aaryagodbole/CodeTwin/action@main
        with:
          review: "true"
      - uses: github/codeql-action/upload-sarif@v4
        if: always() && steps.codetwin.outputs.sarif-file != ''
        with:
          sarif_file: ${{ steps.codetwin.outputs.sarif-file }}
          category: codetwin
```

The summary comment carries a hidden marker and is edited in place on every push. Inline comments carry the
finding's fingerprint, so a finding already on the pull request is not posted again.

### New tests in GitHub Actions

The first job runs the pull request's tests with a read-only token that is not kept in the checkout. It needs no
recorded run. The second one reads its result. Add to the workflow above:

```yaml
jobs:
  new-tests:
    runs-on: ubuntu-latest
    permissions: { contents: read }
    steps:
      - uses: actions/checkout@v7
        with: { fetch-depth: 0, persist-credentials: false }
      - uses: actions/setup-python@v7
        with: { python-version: "3.12" }
      - run: pip install -e ".[test]" codetwin-ai
      - run: "[ -f .codetwin.toml ] || codetwin init"
      - run: codetwin newtests --json > new-tests.json
      - uses: actions/upload-artifact@v7
        with: { name: new-tests, path: new-tests.json }
  codetwin:
    needs: new-tests
    if: ${{ !cancelled() }}                   # a failed check only leaves the section out
    # runs-on and the steps before the action as above, then:
      - uses: actions/download-artifact@v8
        continue-on-error: true
        with: { name: new-tests }
      - id: codetwin
        uses: aaryagodbole/CodeTwin/action@main
        with:
          review: "true"
          new-tests: new-tests.json
```

The other steps of the `codetwin` job run code of the pull request too: installing the project, and the selected tests
after the review. Fork and Dependabot pull requests get a read-only token there. The author of any other pull request
can already push to the repository.

## Adding an analyzer

Create `src/codetwin/review/analyzers/<name>.py`:

```python
from ..context import ReviewContext
from ..model import Finding, Severity

NAME = "my_check"
DEFAULT = True          # False = only with --only my_check


def analyze(ctx: ReviewContext) -> list[Finding]:
    sec = ctx.section("changed_symbols")        # a report section of the decision ({} if missing or failed)
    return [Finding("CT0xx", Severity.LOW, "title", "why it matters", path="src/a.py", start_line=3)]
```

Add the rule to `rules.py` first, add a test in `tests/test_review.py`, and document it in the table above.
Analyzers only read the context; they must not change the selection, the decision or the evidence store.

## Settings

```toml
[review]
analyzers = ["residual_risk", "untested_change", "blind_spots", "contracts", "cross_repo", "forgotten_change", "dependency_guard"]   # default: all evidence analyzers
skip = ["blind_spots"]

[review.dependencies]             # CT009: packages this change adds (package.json, requirements*.txt, pyproject.toml)
registry = true                   # default false: look added names up on npm / PyPI
min_age_days = 7                  # report packages and versions younger than this
ignore = ["@acme/*", "acme-*"]    # private packages: never sent to a public registry, never reported
```

With `registry = true`, the names of **added** packages (nothing else) go to registry.npmjs.org, api.npmjs.org,
pypi.org and pypistats.org. Put private package names in `ignore` first. `CODETWIN_OFFLINE=1` switches lookups off.
In a pull request the settings are read from the base commit, so a pull request cannot switch lookups on or add to
`ignore` itself. Answers are cached in `~/.cache/codetwin/registry.json` (or under `$XDG_CACHE_HOME`) for a day, "not
found" for an hour.

- Only a 404 from the registry, or npm listing the package as unpublished, counts as missing. A timeout, 429 or 5xx is a line in the review's notes.
- The version that is age-checked is the exact one in the manifest, else the lockfile's (`package-lock.json`,
  `poetry.lock`, `uv.lock`; the newest if it locks several), else the latest; the finding says which.
- A look-alike is reported only when the package is under 90 days old or has under 1,000 downloads a week. Names are
  compared with a short built-in list (`src/codetwin/evidence/popular_packages.py`), so look-alikes of other packages
  are not found.

## Output schema (`--format json`)

```json
{"schema": 1, "decision": "proceed", "residual_risk": 0.031, "alpha": 0.1, "blocking": false,
 "counts": {"critical": 0, "high": 0, "medium": 1, "low": 0, "info": 0},
 "selected": ["tests/test_price.py"],
 "files": [{"path": "src/shop/price.py", "changed_lines": 4, "tests": ["tests/test_price.py"], "findings": 1}],
 "findings": [{"rule": "CT002", "severity": "medium", "title": "...", "message": "...", "source": "evidence",
               "path": "src/shop/price.py", "start_line": 9, "end_line": 10, "evidence": ["..."],
               "suggestion": "...", "analyzer": "untested_change", "fingerprint": "3f9c..."}],
 "notes": []}
```

Status: built and tested; not part of the paper's evaluation.
