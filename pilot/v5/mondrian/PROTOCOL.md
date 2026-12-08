# Exploratory analysis: class-conditional (Mondrian) calibration

Written 8 Dec 2026, after the main results were known and before this analysis was run. Exploratory.

Question: the main guarantee is marginal within a project. Does the marginal calibration hide a higher miss rate
on changes with a blind spot, and does calibrating separately per class (Mondrian conformal risk control) hold the
target within each class, at what cost?

Classes, known before selection: a change has a blind spot if any of the line-level triggers of the design fired
(dynamic call, untested change, static/runtime conflict, load-time change; the `trig_line` facts), otherwise not.

Methods, at alpha in {0.05, 0.10, 0.20}, same data, split, model and gamma as the main study:
- marginal ACI (the main study's ACI), evaluated per class;
- Mondrian ACI: for a test change of class g, the calibration window is the k_g most recent earlier changes of
  class g in the same project, k_g the number of class-g changes in the project's calibration split, and the
  level alpha_t is updated only by class-g changes. With no class-g calibration change the full suite runs.
Metrics per class and language group, macro over groups: miss rate, time saved, number of groups above alpha.
