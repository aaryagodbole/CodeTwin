# RQ6, the risk in use: stale evidence and the promise monitor (pre-registration)

Written before these analyses were run. Data: the collected changes of the main study (scaled sample, single- and
mixed-language histories), loaded with the study's own loader (pilot/analyze.py) and split as in the main study
(first 40% of a project's changes calibrate, the rest are test changes).

## A. Stale evidence
For test change c_i of a project (time order), select by file coverage using the recorded run (snapshot) of the
parent of change c_{i-k} instead of c_i's own parent, for k in {0, 1, 2, 5, 10, 20}: the tests whose recorded
coverage includes a changed source file of c_i, plus the tests c_i adds or changes, plus every test of c_i's
universe that the older run did not record (unknown tests are run, as the tool does). A change is missed if an
affected test (study ground truth) is outside the selection. To compare k fairly, only test changes with i >= 20
and an available snapshot for every k are used. Reported per language group and macro-averaged: miss rate and
share of tests selected, for each k.

## B. Promise monitor
For each project and target alpha in {0.05, 0.10, 0.20}, take the per-change misses of the threshold fitted once on
the calibration changes ("static", RQ1), in time order. The monitor is the tool's rule
(src/codetwin/report/promise.py): over the last 50 changes, alert when the lower end of the 95% Wilson interval of
the miss rate exceeds alpha (checked after every change, once at least 20 changes are seen). A project *breaks*
its promise at alpha if its miss rate over all its test changes exceeds alpha.
- Detection: share of breaking (project, alpha) cases with at least one alert.
- False alarms: share of non-breaking cases with at least one alert.
- Delay: changes from the first change at which the running miss rate exceeds alpha and stays above it until the
  end, to the first alert (negative = the alert came first); median over detected cases.
Reported pooled over projects and per language group.

## Reporting
All groups, including ones with no breaking case. These analyses were added after the main pre-registration.

## Deviation (8 Dec 2026, before the monitor was run on any other data)
On the scaled sample no project had 20 test changes, so analysis B produced no case. The monitor, unchanged, is
run on the other collected histories of the main study whose projects are longer: the larger Python projects and
the mixed-language (Python/TypeScript and others) repositories. Their misses of the once-fitted threshold had not
been inspected per change. Everything else in B is unchanged; the result is reported as an analysis on these
projects only, with the language mix it has.
Correction to the deviation above, before running: the mixed-language run of the study turned out to be a two-commit
smoke run per repository, so it is not used. The monitor runs on the Python projects of the main study (five history
projects and three larger ones), whose histories are long enough; the result is therefore Python-only and is reported
as such. Risk models are trained leave-one-language-out on the other groups, as in the main study.
Second correction, before any result: the five Python history projects are stored on this machine only in the
collector's older format, which the study loader does not read, so the monitor runs on the three larger Python
projects (pygments, rich, sqlglot).

Third correction (8 Dec 2026, written before any artifact of the run below was downloaded or read): to give the
monitor histories long enough in every language group, the workflow `study-v5-long` (GitHub Actions run 48024835298)
collected the last 80 source-changing commits of 20 projects, two per language group (Python, Go, Java, JavaScript,
TypeScript... as listed in the workflow; ten groups). The monitor of analysis B runs on all of these projects,
unchanged (Wilson lower bound over a window of 50, at least 20 seen changes, alpha in {0.05, 0.10, 0.20}), with risk
models trained leave-one-language-out within this set, by `promise_multi.py`. Projects whose collection jobs did
not finish, or that yield fewer than 20 test changes, are reported as missing, not replaced. If some jobs are still
running when this is first run, the result is labelled partial and rerun once the run has finished; only the final
run is reported. The Python-only check on pygments, rich and sqlglot stays in Online Resource 1 as it was.
Clarification to the third correction, before any download: the workflow contains no Python project, and its
TypeScript and JavaScript projects form one group, as in the main study. The set therefore has nine groups (Go,
JS/TS with four projects, Rust, Java, PHP, C#, Ruby, Kotlin, mixed), not ten; Python is covered only by the earlier
check on pygments, rich and sqlglot, which is reported separately.
