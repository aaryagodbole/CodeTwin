# Exploratory: per-test versus per-change calibration

Written 8 Dec 2026, after the main results were known and before this analysis was run. Exploratory.

Question: the closest prior work calibrates a run-or-skip decision per test. Does a per-test guarantee give a
per-change one, or does the per-change formulation of the article matter?

Same data, split, leave-one-language-out risk model and scores as the main study; static calibration on the first
40% of each project's changes; alpha in {0.05, 0.10, 0.20}.
- Per-test: the loss of a calibration pair (change, affected test outside the forced set) is 1 if the test's score
  is below the threshold; the threshold is chosen by conformal risk control over all such pairs of the project
  (n = number of pairs), so that the expected share of missed affected tests is at most alpha. No pair: all tests.
- Per-change: the static threshold of the main study (loss per change, Eq. 3/4 of the article).
Metrics per group and macro: change-level miss rate, test-level miss rate (share of affected non-forced tests left
out), time saved; number of groups whose change-level miss rate exceeds alpha.
