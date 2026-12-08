# Forgotten-change hints (CT008): pre-registration

Written before any of the data below was mined. Settings are those of the CodeTwin review rule CT008
(`src/codetwin/review/analyzers/forgotten_change.py`) and are not tuned on these results.

## Question
When a developer leaves out a file that the change needed, does a co-change hint (ROSE-style, Zimmermann et al.,
ICSE 2004) name that file, and how often does it raise a hint on a change that left nothing out?

## Projects (fixed list, no replacements after mining starts)
The first three selected repositories of each language in `pilot/v5/sample_projects.json` (list order), plus three
Python projects of the earlier study: pallets/click, marshmallow-code/marshmallow, Delgan/loguru.
A repository that cannot be cloned is reported as missing, not replaced.

## Commits
Non-merge commits on the default branch, newest last. The newest 1000 qualifying commits are evaluated; each uses
only the 2000 non-merge commits before it as history (no look-ahead). Commits touching more than 30 files are
ignored for history and evaluation. A qualifying commit changes at least two code files of the same extension
(code extensions: .py .go .java .kt .js .jsx .ts .tsx .mjs .cjs .rs .php .rb .cs).

## Hint rule (as in CT008)
For each changed file a, partners b (b not in the change, same extension as a) with at least 3 shared commits and
confidence shared/commits(a) >= 0.5; at most 3 per changed file, most confident first. Hints = union over a.
(The tool also requires b to exist in the working tree; history mining cannot check this and keeps b.)

## Measures
Leave-one-out: for each qualifying commit C and each file f in C (same-extension group with >= 2 files), the query
is C minus f. A query *fires* if it yields any hint; it is a *hit* if f is among the hints.
- Recall = hits / queries.  Precision = hits / hints given (micro, over queries that fired).
- Noise = share of complete commits C for which the rule gives any hint (an upper bound on false alarms: some may
  be real forgotten files).
- Baseline: the 3 files of the same extension changed most often in the history window (popularity), excluding the
  query's files. Reported with the same recall and precision.
Per language group and macro-averaged over groups. 95% bootstrap intervals over commits (2,000 resamples).

## Reporting
All projects and groups are reported, including ones where the rule does worse than the baseline.

## Deviations (recorded after the first run attempt, before any result was seen)
- 8 Dec 2026: `git log` now runs with `--no-renames`. With rename detection on, the partial (blob-less) clones
  fetched file contents one by one and the run stalled. A renamed file therefore counts as one file deleted and one
  added, as in ROSE's transactions; the hint rule and all settings are unchanged.
