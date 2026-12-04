# Study v5: analyses fixed before they are run on held-out data

Written on 3 December 2026, before any of the analyses below was run. The settings here are not changed after
they are run.

## Language balance (applies to every analysis)

1. No data set is used for development. Every value below (step sizes, CUSUM constants, budget window, batch
   size) is fixed here from the cited methods' defaults or chosen in advance; none is tuned on any project.
2. Every analysis is reported per language group: Python (history projects and larger projects), Go,
   JavaScript/TypeScript, Rust, Java, PHP, C#, Ruby (where the data could be collected), and the mixed-language
   repositories as their own group. The headline number of each analysis is the macro-average over groups,
   each group weighted equally, so that a group with more projects does not dominate. Pooled (micro) numbers
   are reported second.
3. The test-level risk model is trained leave-one-language-out for every group, Python included: a group's
   changes are scored only by a model trained on the other groups.
4. Disclosure: the ideas behind these analyses came from the earlier results on Python projects, where the
   authors saw that line coverage misses tests silently, that a once-fitted threshold can drift and that
   co-changed tests often pass on the old code. Those results motivated the analyses but no setting below was
   tuned on them.

All analyses reuse the per-change records, the risk model (trained leave-one-language-out, point 3), the first 40% of each
project's changes as calibration changes and the targets alpha in {0.05, 0.10, 0.20} of the earlier studies.

## A1 Coverage-anchored selection

For change c with tests added or modified F(c) and file-coverage set FC(c) (tests that executed a changed
file in the previous version):

    S(c) = F(c) ∪ { i ∈ FC(c) : p(i) ≥ λ }

Tests outside FC(c) ∪ F(c) are not selected. λ is chosen with the same calibration procedures as the plain
selection (static conformal risk control, and adaptive conformal inference with gamma = 0.02), with the loss of
a calibration change defined on S(c). With λ = 0 the selection equals file coverage plus F(c).
Reported: miss rate and time saved per target, per project group, against file coverage and the plain selection.

## A2 Dynamically tuned adaptive conformal inference (DtACI)

Following Gibbs and Candès (JMLR 2024): K = 8 experts with step sizes gamma_k in {0.001, 0.002, 0.004, 0.008,
0.016, 0.032, 0.064, 0.128}. Each expert k keeps its own level alpha_t^k and updates it like ACI,
alpha_{t+1}^k = alpha_t^k + gamma_k (alpha - err_t^k), where err_t^k marks whether the selection at level
alpha_t^k would have missed an affected test of change t. The level used for change t is the weighted average
of the experts' levels. Weights: w_{t+1}^k ∝ w_t^k exp(-eta * pinball_alpha(beta_t, alpha_t^k)), then mixed
with the uniform distribution, w <- (1 - sigma) w + sigma / K, where beta_t is the largest level at which the
selection of change t would have been safe. Fixed values: eta = 2.0, sigma = 1 / 80. Applied to the plain and
to the anchored selection. Reported as A1.

## A3 Test error budget

A team allows at most B = alpha * W missed changes in each window of W = 30 consecutive test changes. For
change t of the window with m misses so far, the level used is

    alpha_t = clip( (B - m) / (W - t + 1), 0, 1 )

and the selection is the conformal selection at level alpha_t calibrated on the calibration changes. When
the budget is used up (alpha_t = 0) every test runs. Reported per target: share of windows whose misses exceed
B, mean misses per window, time saved; against a fixed level alpha.

## A4 Drift alarm

A one-sided CUSUM on the miss indicators e_t of the static (once-fitted) selection at level alpha:

    S_0 = 0,  S_t = max(0, S_{t-1} + e_t - alpha - k),  alarm when S_t > h,  with k = alpha / 2, h = 2.

A violation period is a window of 20 consecutive test changes whose static miss rate exceeds alpha + 0.05.
Reported: alarms, violation periods, the share of violation periods preceded by an alarm within the 20 changes
before their end, and false alarms (alarms with no violation period starting within 20 changes).

## A5 Blind-spot price tag

For each line-level trigger k (dynamic call, untested change, static/runtime conflict, module-level change) and
for the risk rule r(c) > alpha, the difference in the miss probability of line-coverage selection between test
changes with and without k:

    ΔR_k = P(miss | k) - P(miss | not k)

with a 95% bootstrap interval (10,000 resamples of changes) and the share of all misses that occur with k.
Reported per project group.

## A6 Conformal culprit set (simulation)

Batches of b = 4 consecutive test changes. For every change j with a detected seeded fault, the batch is j and
its three predecessors, and the failing test f is the first detecting test of the fault (in path order). For
every change m of the batch, s_m = p_m(f), the model's probability that test f is affected by change m, computed
from the evidence available before m. The culprit set is {m : s_m >= q}, where q is the floor(alpha (n + 1))-th
smallest culprit score s_j over the n batches whose culprit lies in the calibration changes (split conformal;
the set contains the culprit with probability at least 1 - alpha under exchangeability). Reported: empirical
coverage and mean set size for alpha in {0.05, 0.10, 0.20}, against the trivial set of all b changes.

## Note added on 4 December 2026, before this file was made public

The code of A3, A4 and A5 (pilot/v5/analyses_v5.py) was checked once on the Python projects (the five history
projects and the three larger ones) with leave-one-project-out training, to see that it runs. No setting above
was changed after that run. Its numbers are not reported; the reported run uses leave-one-language-out
training on all language groups. In that check, the budget rule of A3 exceeded its budget in most windows at
alpha = 0.05 (a budget of 1.5 missed changes per window), which is a property of the pre-registered rule and will
be reported as such.

## Note added on 4 December 2026: code check of A1 and A2

The code of A1 and A2 (pilot/v5/main_v5.py) was run once on a subset of three projects (itsdangerous, toolz and
one study-v4 Go repository) only to see that every method produces a result for every group. Its numbers were not
looked at, and no setting was changed.
