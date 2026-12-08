# Semantic no-op commits across language groups: pre-registration

Written before any content of the commits below was read. Classifiers are those of the CodeTwin tool, unchanged:
Python uses `codetwin.evidence.noop.classify_source` (abstract syntax trees with docstrings removed); every other
language uses the tree-sitter token comparison of the generic adapter (`Generic._tokens`), which drops comments and
whitespace. Annotation-only means equal once type annotations are also dropped (where the language spec lists them).

## Question
How often does a commit change code files without changing what the program does, in each language group?
(The Python study, RQ5, found 12.3% of history test changes to be no-ops and none changed a test outcome.)

## Repositories
The same 30 repositories as the forgotten-change analysis (pilot/v5/forgotten/PREREGISTRATION.md).

## Commits and files
The newest 1000 non-merge commits of each repository (all, if fewer). A commit counts if it modifies at least one
code file of a language the classifiers support (.py .go .java .kt .js .jsx .mjs .cjs .ts .tsx .rs .php .rb .cs).
Each such file is classified old vs new: noop, annotation, semantic or unparsable. Added, deleted or renamed code
files count as semantic. A commit is a *no-op* if all of its code files are noop, *annotation-only* if all are noop
or annotation and at least one is annotation, *unparsable* if any is unparsable and none is semantic.

## Measures
Per group: share of counted commits that are no-op, annotation-only, and unparsable; macro-average over groups;
95% bootstrap intervals over commits (2,000 resamples). No test is run, so this measures how common such commits are,
not whether they change test outcomes (that was RQ5 on Python).

## Addition (8 Dec 2026, before it ran): do no-op changes change test outcomes, in every language?
The collected changes of the main study (single-language histories) store the test run of each change and of its
parent. For the 27 repositories of this analysis that are also in that sample, every collected change is classified
as above (contents read from the same clones). For each no-op change, a test file's outcome *changes* if it passes
on one side and fails on the other, among test files run on both sides. Reported: no-op changes found per group, and
how many changed at least one test outcome (each such case is inspected and reported, since flaky tests can cause it).
