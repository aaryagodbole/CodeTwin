# Exploratory analysis: the calibration layer on several base selections and scores

Written 8 Dec 2026, after the main results of the study were known and before this analysis was run.
It is exploratory and not pre-registered; the article reports it as such.

## Question
Proposition 1 says that the layer needs only a base selection U and a score p. Does the observed miss rate stay
within the target on bases and scores other than the two reported in RQ2, and what does the layer save on each?

## Guarantee used (Proposition 2 of the revised article)
For a base selection U(c) with forced tests F(c), let S_l(c) = F(c) | {i in U(c): p(i) >= l} and define the
excess loss L'_j(l) = 1{A(c_j) is inside F(c_j) | U(c_j) and A(c_j) is not inside S_l(c_j)}: a miss that the
base itself would not have made. L' is in {0,1}, does not decrease in l, and is 0 for the base itself. The
threshold is chosen by conformal risk control on L' and falls back to the base when no l qualifies, so the
expected excess miss rate is at most alpha and the selection never runs a test outside F | U.

## Settings (fixed now)
- Data: the history projects of the main study (data/python and data/v5 of replication package v3), the same
  split (first 40% calibrate, the rest are test changes), the same leave-one-language-out risk model.
- Bases: whole suite T (absolute loss, fallback T, as Proposition 1); file coverage; line coverage; static import
  reachability (tests that import a changed module, the `static_reach` fact), each with F added.
- Scores: the learned model p(i); the co-change share x_co of each test (no training).
- Calibration: adaptive conformal inference with gamma = 0.02 on a window of the k most recent changes, k the size
  of the calibration set, as in the main study, with err_c = the excess loss of change c.
- Targets: alpha in {0.05, 0.10, 0.20}.
- Metrics per language group and macro-average over groups: miss rate of the selection, miss rate of the base,
  excess miss rate, time saved by the selection and by the base. "Within target" means the observed excess miss
  rate is at or below alpha.
- Short histories: results are also reported separately for projects whose calibration set has at least 19
  changes, the smallest size at which alpha = 0.05 can be promised (alpha >= 1/(n+1)).
- Sanity check before reading any layer result: the file-coverage base must reproduce the main study's macro
  file-coverage miss and saving (1.3% and 74.4%); if not, the analysis is stopped and fixed first.
- The same script is run unchanged on the long-history set of run 48024835298 once that run has finished.
Revised before any run (8 Dec 2026): the risk model is trained, as in the main study, on every other language including its pull requests; only history projects are evaluated.
