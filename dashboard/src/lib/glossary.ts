// Plain-language meanings of the words the dashboard uses. One place, so every page explains a word the same way
// (shown on hover by <Term>, listed on the Help page).
export type Entry = { term: string; simple: string; example?: string };

export const GLOSSARY = {
  change: { term: "Change", simple: "Code you edited since the last recorded commit, or one commit from the project's history.",
    example: "Editing one function in itertoolz.py is one change." },
  selection: { term: "Selected tests", simple: "The test files CodeTwin says to run for a change. The rest are skipped to save time.",
    example: "Selected 1 of 12 test files: only 1 runs, 11 are skipped." },
  "residual-risk": { term: "Residual risk (risk left)", simple: "The chance that one of the skipped tests would have caught a bug in this change. Lower is safer.",
    example: "2% residual risk: about 2 changes in 100 like this one could skip a test that mattered." },
  target: { term: "Risk target", simple: "The most risk you accept. If the risk left is above it, CodeTwin does not skip tests.",
    example: "Target 10%: CodeTwin keeps the share of changes that skip a needed test at about 10% or less." },
  proceed: { term: "Proceed", simple: "The risk left is under the target, so it is safe to run only the selected tests." },
  abstain: { term: "Abstain", simple: "The evidence is too weak to skip tests safely, so CodeTwin asks you to run more of them instead of guessing.",
    example: "A change to code no test runs: CodeTwin cannot judge it, so it abstains." },
  missed: { term: "Missed a needed test", simple: "A test the change really affected was skipped. Found later by running every test once." },
  "miss-rate": { term: "Miss rate", simple: "Out of all changes checked so far, the share that skipped a needed test. CodeTwin keeps it under the target." },
  checked: { term: "Checked change", simple: "A change for which every test was later run once, so we know which tests it really needed. Only these count in the results.",
    example: "126 checked changes from toolz's real history." },
  calibration: { term: "Calibration", simple: "CodeTwin learns from checked changes how much to trust its own scores, so the risk it reports matches what really happens." },
  score: { term: "Test score", simple: "How likely CodeTwin thinks a test is to be affected by the change, from 0 (no link) to 1 (surely affected)." },
  cutoff: { term: "Cut-off score", simple: "Tests scoring at or above this number are selected. Calibration picks it so the risk target holds." },
  coverage: { term: "Coverage", simple: "Which lines of code each test actually runs, recorded once by running every test with a tracer." },
  "recorded-commit": { term: "Recorded commit", simple: "The commit where CodeTwin ran every test once and saved what each test runs. Changes are compared with it." },
  hotspot: { term: "Hotspot", simple: "A file that changes often and has functions no test runs: the most likely place for an unnoticed bug." },
  "co-change": { term: "Files that change together", simple: "Two files edited in the same commits again and again. If you change one and not the other, you may have forgotten it." },
  "weak-test": { term: "Weak test", simple: "A test that runs a function but would not fail if the function were broken. Coverage counts it, but it protects nothing." },
  mutation: { term: "Mutation (broken copy)", simple: "CodeTwin breaks a function on purpose and runs its tests. If no test fails, those tests are weak for that function." },
  unresolved: { term: "Unresolved link", simple: "Code that calls something by a name built at run time, so CodeTwin cannot see statically what it calls." },
  importers: { term: "Used by", simple: "Other files that import this file. Changing it can affect them." },
  "other-repos": { term: "Other repositories", simple: "Separate projects that use this one (like partd uses toolz). A change here can break their tests too." },
} satisfies Record<string, Entry>;

export type TermKey = keyof typeof GLOSSARY;
