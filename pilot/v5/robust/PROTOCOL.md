# Exploratory robustness analyses requested by our own review of the revised article

Written 8 Dec 2026, after the main results were known and before any of these analyses was run. Exploratory, not
pre-registered; reported as such. Data, split, risk model (leave-one-language-out, pull requests in training) and
ACI settings are those of the main study unless stated.

R1 Reliability of r(c). For the ACI selections at alpha = 0.10 (not anchored), per test change: r(c) as in the
   main study (isotonic recalibration on the calibration changes, product formula) and whether the selection
   missed. Per group and macro: mean r(c), observed miss rate, Brier score, Brier score of a constant forecast at
   the group's observed rate, expected calibration error over five equal-width bins, and the AUC of r(c) for
   separating missed from safe changes.
R2 Fault-based ground truth. On test changes with at least one extreme mutant that some test kills: the share of
   such mutants for which the selection contains at least one killing test. Methods: file coverage, line coverage,
   ACI at alpha = 0.10, anchored ACI at alpha = 0.10, ACI with abstention at alpha = 0.10.
R3 Uncertainty of the layer's gain. Anchored ACI minus file coverage, for time saved and miss rate, at alpha in
   {0.05, 0.10, 0.20}: 95% interval of the macro difference from 2000 bootstrap resamples of projects within
   each group (seed 0).
R4 Sensitivity. ACI and anchored ACI at alpha = 0.10 with gamma in {0.005, 0.01, 0.02, 0.05} (calibration share
   0.4), and with calibration share in {0.3, 0.4, 0.5} (gamma 0.02): macro miss, macro saving, number of groups
   above the target.
R5 Sampled test universe. Projects are split by whether their test universe holds every test file of the project
   (meta window_tests) or a sample. For both strata: file coverage, line coverage, ACI and anchored ACI at
   alpha = 0.10, macro over groups present in the stratum.
