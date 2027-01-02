# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). Every pull request adds a line under **Unreleased**
(Added / Changed / Fixed / Removed), so a regression can be traced to the change that introduced it.

## [Unreleased]

### Added
- `codetwin.github_url` (`#142`): parse GitHub repository, `tree`, `blob`, `pull/<n>`, `commit`, and `compare` `https://github.com/` URLs into typed targets (resolving slash-containing refs against the remote), and safely fetch into a single-slot cache per repository (including PR head + merge base) with hooks disabled, live size-limit termination, and timeouts.
- `codetwin savings --cost`, `GET /api/savings?cost=true` and the overview card *Estimated CI money saved*: saved test minutes priced per runner type (GitHub-hosted rates by default, `[cost]` in `.codetwin.toml`), per week and month, with the assumptions and always next to the observed miss rate (`docs/cost.md`, #158).
- `codetwin kg unreached`: source files that no import, test run, co-change or dynamic call reaches, each with the links checked. A candidate list to review, never a verdict: unknown is not dead (#127).
- MCP tool `get_flaky_tests(test=None)` (`src/codetwin/mcp_tools/get_flaky_tests.py`): returns tests that both passed and failed on the same commit (excluding `working-tree` outcomes), grouped by test and sorted by failure count, so agents can avoid fixing code on flaky failures; `test` accepts a file path or a `file::case` node id.
- Dashboard overview: decisions that edited only tests are listed under the change columns, which draw only changes with a score and an outcome (#134).
- Dashboard decision page: card *How far to trust a green run* with the signals of report section `trust`; `GET /api/decisions/{id}` returns the report sections as `sections`, as the cloud API does (#123).
- `codetwin review --new-tests [FILE]` (Action input `new-tests`, a file made in a separate job) and `codetwin explain --new-tests`: which new or edited tests pass on the base commit too, in the review comment, the review JSON and `explain` (#124). The Python, Go and TypeScript samples check it in CI.
- `docs/evaluation.md` and `scripts/trust_eval.py`: whether changes with more `trust` warnings were missed more often in the study data (exploratory, #123), and what is known about tests written by AI assistants (#124).
- Report section `trust` (#123): how far a green run of the selected tests can be trusted for this change, one signal per piece of evidence (test gaps, changed symbols no test ran, weakcheck not run, freshness, unknowns and files without runtime evidence, connected repositories, change-level risk), each ok, warning or unknown with a sentence and its evidence; no single score. Sections can set `READS_SECTIONS = True` to run after the others and read their results.
- Dependency guard in `codetwin review` (CT009, #156): npm and Python packages a change adds that are not on the registry, were published under 7 days ago, or are one typo from a popular name. Off until `[review.dependencies] registry = true`, because it sends the added names to npm and PyPI; `CODETWIN_OFFLINE=1` switches it off, `ignore` keeps private names out. Never blocks.
- `codetwin newtests [--json]` and MCP `verify_change(check_new_tests=true)` (#124): run the change's new or edited test files on the base commit (source files put back in a scratch copy) and report which fail there (`fail_on_base`), which pass there too (`pass_on_base`: they check behaviour that already existed) and which could not be run (`not_loaded`).
- `codetwin push` (`#82`): `outcome.failing` now sends up to 500 new failing test case ids from skipped, affected tests recorded during `codetwin learn` (`0007_decision_failure.sql`), and the GitHub Action adds an opt-in `learn` input (default `"false"`) to run `codetwin learn` and upload the outcome after the tests.
- README: results of the current study (97 projects, 9 languages), live dashboard link and an up-to-date roadmap (#121).
- `codetwin flaky [--json]` command (`src/codetwin/commands/flaky.py`): list tests that both passed and failed on the same commit (excluding `working-tree` outcomes), grouped by test and sorted by failure count.
- MCP tool `list_decisions(limit=10)` (`#56`, `src/codetwin/mcp_tools/list_decisions.py`): returns recent stored decisions (newest first, `limit` clamped to `1..100`) with summary counts of verdicts and labelled misses.
- Minutes-saved report (`#55`): `src/codetwin/savings.py`, `codetwin savings [--json]` command, and `GET /api/savings` endpoint reporting test time saved across stored decisions plus abstention, miss, and skipped counts.
- Dashboard server endpoints: `GET /api/runs` (recorded test runs, newest first, bounded by `limit`) and `GET /api/runs/{sha}` (single run with `durations` sorted slowest first and `failing_cases`), backed by `Store.run_summaries()` / `views.run_summaries()`, plus `RunSummary` and `RunDetail` types in `dashboard/src/lib/api.ts`.
- `codetwin decisions [--limit N] [--json|--csv]` command (`src/codetwin/commands/decisions.py`): list stored decisions newest first in terminal table, JSON, or CSV format (#53).
- Dashboard "Check my change" page: see the change, get the tests to run and run them from the browser (`/api/change`, `/api/select`, `/api/run`, `/api/sample-change`), plus a help page with a glossary of plain-language terms, an AI explanation on each decision, and plain-word labels on the overview.
- Hosted dashboard with real data (cloud mode): decisions, summary and calibration of `aaryagodbole/CodeTwin` come
  from CodeTwin Cloud, uploaded by the project's own CI on every pull request (OIDC); the dependency graph and impact
  views come from a snapshot of the repository itself (`scripts/repo_snapshot.py`, paths and links only). A banner
  says where the numbers come from.
- Dependency graph redesign: nodes are cards with their name inside, coloured by area of the repository (fixed
  categorical palette, up to seven areas plus "other", the same colour in every view; tests have a dashed outline);
  a *Folders* view laid out in layers (dagre) with line thickness for the number of links, the default above 40
  files; a *Files* view of one folder and its neighbours (force layout that respects card sizes); full-width canvas
  with a dot grid, floating details, a legend of areas and a Fit button.
- Connected repositories by URL: `[[repos]]` entries take `url` (https, ssh or file; optional `ref`) as well as
  `path`, any number of each. `codetwin repos --sync` (or `crossrepo --sync`) clones them into `.codetwin/repos`;
  analysis stays offline and reports an unsynced entry as an unknown. `codetwin repos` lists every entry and its
  state. The Action syncs before selecting (`sync-repos`, default on). URLs with credentials, `ext::` and
  duplicate names are refused with a stated reason. Migration 0006 adds the `not-synced` and `invalid` statuses.
- `select --json` and `codetwin explain` report `risk_before`, the estimated residual risk of the first selection,
  next to `residual_risk`, the risk of the tests that run (#96).
- Report section `freshness` (`src/codetwin/report/freshness.py`): how many commits old the recorded evidence is (merged commits count), `stale` when that exceeds `[freshness] stale_after` (default 20) or when the recorded commit is gone from a complete history, with a hint to run `codetwin record`. The age is `null` when it cannot be established (other branch, older checkout, shallow clone). Git failures other than an unknown commit are shown as a broken section, not hidden as an unknown age.

### Changed
- The Python package is now named `codetwin-ai` (wheel `codetwin_ai-X.Y.Z-py3-none-any.whl`), because `codetwin` on PyPI belongs to an unrelated project. The import name and the `codetwin` command are unchanged. If you installed an earlier wheel named `codetwin`, run `pip uninstall codetwin` before `pip install codetwin-ai`, so the two packages do not share the same files. The Action's `package` input and the VS Code install command default to `codetwin-ai` (#200).
- License changed from MIT to all rights reserved: anyone may install and run the official, unmodified builds; copying, modifying, redistributing or reselling the code needs written permission. Releases v0.1.0 and v0.2.0 (history up to 19b4bd479c1d) remain under MIT.
- `codetwin push` opens only the store (no language detection, parsers or model) and reads test durations with `Store.run_timing()` instead of loading every coverage line of the base run, so `push --dry-run` stays cheap on large repositories (#78).
- Cleanups from the #104 review: cross-repo analysis reads the dependent's newest run through `Store.latest_run()`; `review` builds one change for selection and review (`Engine.select(change=)`); one `require_unlabelled` guard and message for "decision already has an outcome" (#111).
- CI pins the Rust toolchain together with cargo-llvm-cov, and `dtolnay/rust-toolchain` to its `v1` tag so Dependabot can update it (#108).
- `docs/languages.md` says which nine languages were evaluated, next to "any language" (#121).
- `select` fits the isotonic recalibration once: the `change_risk` report section now uses the recalibrator the decision used (`report.Context.recal`) instead of reading `recal_points()` and fitting it again (#102).
- Engine follow-ups (#111): `Engine.change()` checks that the base run exists (`Store.has_run`) and loads it only when a caller reads `ChangeContext.prev`, so contracts, cross-repo and `run --decision` no longer read every coverage line; the default base has one rule, `Engine.recorded_base()`, used by `change()`, the API and the knowledge graph; removed the unused `ChangeContext.changed_since` and `CalibrationLedger.recalibrator`, and `run_checks` takes the language adapter as a required argument.
- `codetwin push` works with an older cloud (#110): when the cloud refuses the report with 422 only because it does not know fields added in this release (`decision.alpha_t`, `decision.test_files`, `decision.suite_seconds`, `commit.dirty`, `run.job`), push sends it once more without them and warns. Any other refusal is reported as before.
- Reports carry `run.job` (GITHUB_JOB, or the Action's new `job` input for matrix legs), and the cloud's dedup key includes it (cloud migration `0003_report_job.sql`), so two jobs of one workflow run upload two reports instead of the second coming back "already stored"; a retry of either is still deduplicated (#79).
- Each decision stores the commit `select` evaluated and whether the working tree had uncommitted source or test changes on top of it (migration `0008_decision_head.sql`). Outside CI, `codetwin push` sends that commit as `commit.head` (not HEAD at push time) and adds `commit.dirty: true` for a dirty tree; the cloud accepts `commit.dirty` (#81).
- Decision log follow-ups (#109): a foreign-keys-off migration checks only the tables it rebuilds and their child tables, not every table (e.g. `coverage_line`); a decision that already abstained to every test (`fallback = "full"`) no longer gets "running every test instead" appended for files without runtime evidence; AGENTS.md and `docs/output.md` now agree that a new top-level output key is not breaking, and the VS Code `Decision` type has `risk_before`.
- CI: first-party actions (`actions/*`, `github/codeql-action/*`) are pinned to commit SHAs with the version in a comment, in every workflow; the Scorecard workflow reads the default branch from the event instead of hard-coding `dev` (#108).
- `codetwin review` in a pull request asks git for the merge-base once instead of twice, and the cloud `/calibration` endpoint reads only `decision.alpha_t` from each stored report instead of its whole payload (#110).
- `codetwin push` cleans report sections with the store's `finite_json` helper instead of its own copy, so both treat NaN, Infinity and sets the same way (#98).
- `select --json` (and MCP `verify_change` / `recommend_tests`) output a top-level `decision_id`, the stored decision's id (null when nothing was stored). `codetwin push --decision` uploads that decision's base, scores and outcome, so an older decision file no longer picks up a newer decision with the same values; files without the key are matched as before. `review --decision` now refuses a malformed `extras.changed_files.files` instead of skipping the check (#80).
- Engine architecture (ADR 0004, `CONTEXT.md`): one `ChangeContext` per change (`Engine.change()`), a pure selection
  policy (`selection.choose()`), a calibration ledger (`risk/ledger.py`), read models for the API (`views.py`) and
  Python described by a language spec like every other language. Decisions and API answers are unchanged; the
  working tree is parsed once per decision instead of up to six times. `Engine.analyse()` and
  `Engine.without_runtime_evidence()` are removed; `Engine.change()` returns a `ChangeContext`.
- The knowledge graph and the co-change features read git history with one reader (`evidence/history.py`).
- No import cycles left in the package (CodeQL `py/cyclic-import`, #94): `.codetwin.toml` templates live in
  `config_templates.py`, `codetwin init` writes the file, the Python mutant moved into the Python adapter, the
  store's legacy import no longer imports the store, and `ChangeContext` is typed against a small `Workspace`
  protocol.
- `Store.decisions()` reads selections and reasons with one query per table instead of two per row
  (`/api/decisions?limit=500` went from about 1,000 queries to 3, #91).
- `codetwin push` adds `alpha_t`, `test_files` and `suite_seconds` to the report, and the cloud API shows them, so
  its summary, decisions and calibration match `codetwin serve` instead of repeating `alpha` and summing per-test
  times. The cloud no longer invents a target of 10% for a project without one (`alpha` is null).
- `codetwin review` chooses the commit it diffs against once: in a pull request, where the branch left the PR's
  base; elsewhere the recorded base. Findings, the LLM patch, SARIF and inline comments all use that diff, so a
  cached store with an older recorded base no longer reports lines the pull request did not change.
- Dashboard: the theme toggle has a third "system" state that drops the saved choice; theme colours are defined
  once (`light-dark()`); every percentage uses one formatter; SVG gradients have unique ids; the demo detail page
  reuses the decisions list it already downloaded.
- AGENTS.md: wording of the review process aligned (merge `dev` before the first and final review only, what plain
  `/code-review` reviews, `git reset --hard origin/<branch>` is allowed, the review rules live in three files).
- Review process (AGENTS.md, PR template): open pull requests as drafts and mark them ready after the self-review,
  so the code owner is asked only then; merge-review re-runs cover the whole pull request, at most twice, and a
  correctness or security finding left after the second is fixed and read by the code owner; the self-review
  stops by the same rule.
- Isotonic recalibration of risk scores starts only with at least 5 affected and 5 unaffected test examples from
  `codetwin learn`; before that the model's scores are used as they are and `select` says so. A fit on a few points
  used to report 0.0% residual risk (#99).
- `record` stores a run that did not complete (whole-run timeout; pytest exit codes 2, 3, 4) with a warning, and
  `select` never picks it as the default base (a base named with `--base` is used, with a note); `record` then
  exits 1 (#99).

### Fixed
- `learn` and `run` refuse the last stored decision when the working tree has no source change any more (after `select` on a clean tree, which stores nothing). `learn` used to label that older decision against an empty change as "nothing missed" (#109).
- `codetwin learn` on a decision that edited only tests now notices a selected test that was edited again, reverted or deleted after `select` (report section `changed_tests`); it only noticed newly added test files (#109).
- `codetwin review` in a pull request says which files its decision does not cover, when an earlier commit of the same pull request (or one older than it) was recorded, and how many recorded tests ran them (#110).
- `codetwin newtests` lists a new test that did not compile or load on the base as `not_loaded`, not as failing there, and in a GitHub pull request compares with where the pull request left its base (#124).
- VS Code impact graph: also accepts the extension's messages on hosts that relay them from another origin, by a token only the extension and the page know (#110).
- Cloud `/summary` reads only the decision of the newest report, not the whole payload (#110).
- A test runner that hits its time limit now takes its child processes with it, not only the direct child (also on Ctrl-C, SIGTERM and SIGHUP, after a few seconds to clean up), and a configured `[runner] timeout` no longer extends a run past the dashboard's 30-minute request deadline (#133).
- `codetwin select` says "run `codetwin record` again" when the recorded commit is no longer in the repository, instead of failing on a raw `git diff` error; the freshness section reports a recorded commit that was amended or rebased away as stale, and walks a shallow clone's history once (#107).
- One status rule for connected repositories that are not available (`Source.status`); removed the `crossrepo.declared()` wrapper (#112).
- `codetwin crossrepo` now records the synced `ref` in cached URL copies, so changing `ref` in `.codetwin.toml`
  without `--sync` marks the cached copy unavailable (`not-synced`) instead of analysing the old ref; copies
  with a `ref` that were synced before this release need one `codetwin crossrepo --sync` (#138).
- `codetwin crossrepo --sync` clears Windows read-only flags in cached `.git/objects` when removing old or
  partial clones instead of failing or leaving `.partial` folders behind.
- A test file that hits its timeout now makes the recorded run incomplete, so `select` does not use it as a base.
- `codetwin crossrepo` no longer reads a cached copy that was cloned from a different url, and reports malformed
  repository urls as invalid.
- An LLM API key is not sent to a plain `http://` endpoint other than localhost.
- VS Code impact graph: the webview ignores messages from any origin but its own (CodeQL `js/missing-origin-check`).
- Co-change evidence was always empty: `git log --format=@@` is not a valid format, and the error was ignored. It now
  works, reads history only up to the recorded base commit (E5), and a shallow clone or missing history is stated in
  the decision's reasons (#99).
- `record` stores the run and the static facts in one transaction (E6); the store uses SQLite WAL and a 5 s busy
  timeout, so the CLI, the server and the VS Code extension can share it (#99).
- A corrupt `.codetwin/model.json` gives a clear error instead of a raw JSON traceback (#99).
- The stored risk of a decision now describes its stored selection: an abstention to a broader selection keeps
  both risks and states both in its reason (E1), and the override to every test for files without runtime evidence
  recomputes the risk (E2) (#96).
- A change that edits only tests is stored (mode `no-source-change`), so `run`, `learn` and `explain` no longer use
  an older decision; `learn` stores its outcome without changing calibration (E3) (#96).
- The report sections (`extras`) of a decision are stored, so `explain` shows them later (E4, migration 0005) (#96).
- `codetwin run --decision FILE` runs the tests of that `select --json` file; the GitHub Action uses it. A change
  that edits only tests is printed but not stored, so the Action used to run an older decision's tests or none.
- `codetwin learn` stores its label in one transaction, so a run that stops part way can simply be repeated.
- A migration script that fails part way is rolled back.
- `codetwin review` places inline comments only on lines of the pull request's own diff (its base commit from the
  workflow event), not of the diff against an older recorded commit. When that commit is not in the checkout (a
  shallow clone), it falls back to the recorded diff.
- `/api/decisions` returns empty lists, not null, for a decision without selected tests or reasons.

## [0.2.0] - 2026-11-18

Any repository in any language, pull-request review, a code knowledge graph, a normalized evidence store, the
cloud plane (API, uploads, self-hosting) and a redesigned dashboard with a hosted demo.

### Added
- Dashboard redesign: design tokens with a light and dark theme toggle, sidebar layout, residual-risk gauge, sparklines
  and outcome donut on the overview, filterable decisions with expandable rows, area chart of the observed miss rate
  against the target, skeleton, empty and error states. New pages: interactive dependency graph (search, hover
  highlight, details panel), repository analysis (hub files, files without a test, unresolved links) and a decision
  detail page; plain-language help tips throughout. Reads the same API; no engine change.
- Self-hosting: `compose.yaml` (Postgres, cloud API, dashboard), Dockerfiles for the API (non-root, health
  check) and the dashboard (nginx), `docs/self-hosting.md`; CI job `self-host` runs the stack end to end
- `codetwin push`: uploads the decision report to CodeTwin Cloud (GitHub OIDC in Actions, project token when
  self-hosting; https only except localhost; `--dry-run` prints what is sent; `--best-effort` never fails CI).
  Report sections opt in with `PUBLISH = True`. Action inputs `upload` and `upload-server`
- Cloud API (`cloud/`, package `codetwin-cloud`): uploads authenticated with GitHub OIDC (or project tokens
  when self-hosting), strict `codetwin.report/v1` validation, idempotent storage in Postgres, read endpoints with
  the local API's shapes (contract test), 90-day retention cron, operator commands; CI job `cloud` with Postgres
- Contributor process (`AGENTS.md`, `CONTRIBUTING.md`, pull request template): every AI coding tool uses its
  matching skills and self-reviews the whole change right after opening a pull request, before asking for review
  (Claude Code `/code-review`, Codex `/review`, or a checklist); the code owner runs `/code-review` before every
  merge, with at most two re-runs after fixes; the rule against
  hard-coded languages and repositories is listed with the project rules.
- Cloud design: ADR 0003 (a cloud plane that receives decision reports, never code), `docs/cloud.md`
  (report format, API, OIDC uploads, schema, environments, operations) and `docs/data-policy.md`
- Hosted dashboard: a demo mode (`npm run dev:demo`, `build:demo`) reads a snapshot of the API written by
  `scripts/demo_snapshot.py` from a real engine run on `examples/python`; Vercel config (`dashboard/vercel.json`);
  CI job `dashboard-demo` checks the deployment build on every pull request; guide in `docs/dashboard.md`
- `codetwin gaps [--json]`: print the test-gap report (changed lines no recorded test ran) without storing a decision; consecutive lines are merged into ranges in the text output. Exits 2 with the message on stderr when nothing is recorded, and 1 when the section fails (same `error` shape as in `select`).
- Dashboard server endpoints: `GET /api/decisions/{id}` (single decision with selection reasons, per-test risk scores and outcome), `GET /api/flaky` (flaky tests grouped by test and sorted by failure count), and `GET /api/kg` (code knowledge graph with node/edge shapes, `?symbols=false` filtering, and cache).
- Typed client models in `dashboard/src/lib/api.ts` (`DecisionDetail`, `FlakyTest`, `KgNode`, `KgEdge`, `KnowledgeGraph`).
- Report section `test_gaps` (`src/codetwin/report/test_gaps.py`): reports changed lines that ran under no test before the change, mapping them to enclosing symbols and working-tree line numbers.
- `codetwin review`: pull-request review from evidence. Analyzers (one file each, `review/analyzers/`) turn the
  decision into findings at file and line with stable rule ids CT001–CT006 (abstention, untested changed symbol,
  dynamic calls, breaking contract, affected connected repository, file without evidence) and an optional,
  advisory LLM reviewer (CT100, `--llm`) that gets graph context, is capped at medium severity and can never block.
  Output as a Markdown PR comment, GitHub inline review, SARIF 2.1.0 or JSON; `--post-github` updates one summary
  comment per pull request and never repeats an inline comment. The GitHub Action posts it with `review: "true"`.
  Guide: docs/review.md.
- `codetwin kg`: code knowledge graph (`src/codetwin/kg/`) of files, tests, symbols and unresolved links with
  typed evidence edges (imports, covers, co-changes, defines), built from the evidence store; blast radius of a
  change; GraphML and node-link JSON export. Guide: docs/knowledge-graph.md.
- Repository standards: CodeQL and OpenSSF Scorecard workflows, `CODE_OF_CONDUCT.md`, `CITATION.cff`, and
  architecture decision records (`docs/adr/`).
- Language adapters (`src/codetwin/lang/`): any language, not only Python. A generic tree-sitter adapter gives
  static facts (dependencies, dynamic constructs, function spans, load-time code), semantic no-op detection and
  weakcheck mutants; each test file runs on its own with the project's test runner and any of five coverage
  formats (LCOV, Go, JaCoCo, Cobertura, Clover). Specs with import resolution and runner presets for
  JavaScript/TypeScript, Go, Java, Kotlin, Rust, C#, Ruby, PHP and C/C++; other languages via `[language]` and
  `[runner]` in `.codetwin.toml`. `codetwin init` detects the language and runner (`--language` to choose).
  Python results are unchanged (same decisions, selections and report sections as before). Guide:
  docs/languages.md.
- Any repository: languages without a spec get rules built from their tree-sitter grammar; repositories with
  several languages are handled together (`languages = [...]`, one `[lang.<name>]` table each); each test runs
  from its nearest project folder with that folder's runner (monorepos); Python inside a larger repository
  finds its import roots; without a test runner CodeTwin works on static evidence and every affected
  decision abstains and says why. Weakcheck mutants for C#, Ruby, PHP, Rust, C/C++ and Kotlin.
- VS Code extension: activates in every folder, works on every file type, and offers to set up a repository
  that has no `.codetwin.toml` (`codetwin init` + `codetwin record`).
- CI job `languages`: every feature on sample repositories (`examples/`) for Python, JavaScript, TypeScript,
  Go, Java, C#, Rust, Ruby, PHP, C++, an unknown language (Lua) and a mixed repository, each with its real
  toolchain (`scripts/language_smoke.py`).

### Changed
- tree-sitter and its grammars are regular dependencies, so `pip install codetwin` supports every language.
- README: step-by-step development setup for first-time contributors, with Windows (Git Bash) instructions.
- CI: `windows` job runs the full checks and the README commands on Windows for every pull request;
  `.gitattributes` keeps LF line endings so bash scripts work on Windows.
- Report section `semantic_noop`: detects changes that only touch docstrings, comments or formatting (AST unchanged)
  and lists the tests that suffice; annotation-only changes are reported separately and still run tests.
- Report section `change_risk`: calibrated change-level risk q(c) of the selection next to the product formula r(c)
  (prior weights from study v3; refitted from labelled changes once 40 exist). Advisory: decisions still use r(c).
- Report section `promise`: observed miss rate of the last 50 labelled calibrated decisions with a 95% Wilson
  interval, and an alert when even its lower end is above the target.
- Command `codetwin weakcheck`: extreme mutation of each changed function, run against the tests that executed it,
  to find functions that are executed but not checked. Test files that already fail without the mutation are
  run first and left out (`baseline_failures`); functions in added files are reported as `untested`; one-line
  functions keep their header; an unrecorded `--base` is a clear error.
- `codetwin learn` labels the change-level features of the decision it learns from (`change_points`), and only
  when they were computed for that saved decision.

### Changed
- Dependabot keeps the minimum versions in `pyproject.toml` and only proposes Python updates when a release
  falls outside the allowed range (CI already tests the latest versions).

## [0.1.0] - 2026-11-13

Baseline release: the structure every later pull request is compared against.

### Added
- Engine with four layers: evidence (git diff, AST facts, per-test coverage), SQLite evidence store and typed
  impact graph, risk model with conformal calibration and adaptive level, residual-risk estimate with abstention.
- CLI: `init`, `record`, `select` (calibrated and budget modes, `--json`), `learn`, `impact`, `explain`.
- MCP server with `verify_change`, `get_impact`, `recommend_tests`, `explain_decision`.
- Extension points: one file per CLI command (`commands/`), MCP tool (`mcp_tools/`), report section (`report/`),
  database migration (`store/migrations/`) and VS Code feature (`extensions/vscode/src/features/`).
- Output contract `schema: 1` for `select --json` (docs/output.md).
- `codetwin graph`: impact graph around a file or selected lines, with evidence-typed edges; MCP `get_graph`.
- VS Code extension (preview): impact graph of a selection beside the editor (Cytoscape), hover summary,
  follow-selection; select tests, impact of file, record, explain, status bar; prompt to install the CLI.
- Web dashboard (Next.js, static export): overview, system map, decisions, results (observed miss rate vs
  target), impact graph of a file; `codetwin serve` serves it with a read-only FastAPI API.
- GitHub composite action (record on base, select, job summary, run selected tests).
- CI (lint, tests with coverage gate, package build, CLI smoke test, extension and dashboard builds) and release
  workflow (GitHub Release always; VS Code Marketplace, Open VSX and PyPI once configured).
- CI: type checking (mypy), Python 3.13, ruff security and bug rules, `pip-audit` and `npm audit`,
  the repository's own Action on pull requests, read-only default token permissions.
- Rulesets for `main`, `dev` and release tags (`.github/rulesets/`), Codespaces dev container, `SECURITY.md`,
  `docs/github-setup.md`, `release` environment for store tokens.
- LLM settings for explanations: Groq (default) and Gemini (fallback) through their OpenAI-compatible APIs,
  `[llm]` in `.codetwin.toml`, keys from `GROQ_API_KEY` / `GEMINI_API_KEY`, automatic fallback on a missing key
  or rate limit, `codetwin llm [--test]`, `GET /api/llm` status for the dashboard (docs/llm.md).

### Changed
- TypeScript 6.0 for the dashboard and the VS Code extension (TypeScript 7 waits for typescript-eslint support;
  Dependabot ignores it until then). The extension's tsconfig lists `types: ["node"]`, which TypeScript 6 requires.
- Dependencies: GitHub Actions on Node 24 versions (checkout v7, setup-python v7, setup-node v7, upload-artifact v7,
  download-artifact v8); React 19.3.1, Tailwind CSS 4.3.5.

### Security
- GitHub Action: event and repository values (branch name, alpha, selected test file names) are passed through
  environment variables and argument lists, never into shell code; test files with shell syntax in their names
  can no longer run commands.
- VS Code extension: disabled in untrusted workspaces; `codetwin.cliPath` and `codetwin.installCommand` can only
  be set in user or machine settings, so a repository cannot choose which program runs.

### Fixed (found in review before the release)
- Release: the tag is pushed before the GitHub release is created (creating both in one API call was refused
  with HTTP 403); the source package contains only the Python project (it included `dashboard/node_modules`,
  162 MB, now 0.5 MB).
- `codetwin learn` refuses to learn twice from the same decision (it counted the change twice in calibration).
- Budget-mode outcomes no longer move the adaptive level, which tracks the calibrated threshold only.
- Database connections are closed after every CLI command, MCP call and API request.
- Coverage evidence is merged with sets instead of re-sorting per context (faster on large suites).

[Unreleased]: https://github.com/aaryagodbole/CodeTwin/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/aaryagodbole/CodeTwin/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/aaryagodbole/CodeTwin/releases/tag/v0.1.0
