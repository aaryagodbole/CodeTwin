# Code knowledge graph (`codetwin kg`)

One typed graph of the recorded commit: the repository, its source files, test files and symbols (functions,
methods, classes), linked by edges that each say which kind of evidence found them. It is built from the evidence
store (`docs/database.md`), never edited by hand, and rebuilt whenever it is needed.

```bash
codetwin kg stats                                   # node and edge counts by kind
codetwin kg blast src/shop/calc.py:5                # what a change at that line can affect
codetwin kg blast src/shop/calc.py                  # ... anywhere in the file
codetwin kg export --format graphml -o graph.graphml   # Gephi, yEd, Cytoscape, Neo4j (apoc.import.graphml)
codetwin kg export --format json -o graph.json      # node-link JSON (D3, NetworkX, the dashboard)
```

The web dashboard API also exposes the knowledge graph via `GET /api/kg` (see `dashboard/README.md`).

## Schema

| Node kind | Id | Attributes |
|---|---|---|
| `repository` | `repository:<name>` | |
| `file` | `file:<path>` | |
| `test` | `test:<path>` | |
| `symbol` | `symbol:<path>::<Qualified.name>` | `symbol_kind` (function, method, class), `file`, `start`, `end` |
| `unknown` | `unknown:<path>` | `detail` (e.g. `dynamic calls (getattr)`) |

| Edge kind | From → to | Evidence | Attributes |
|---|---|---|---|
| `contains` | repository → file/test | structure | |
| `defines` | file → symbol | static | |
| `imports` | file → file | static | |
| `covers` | test → file, test → symbol | runtime | `lines`: lines executed on the recorded commit |
| `co_changes` | file ↔ file | co-change | `commits`: times committed together (≥ 2; commits of > 30 files ignored) |
| `unresolved` | file → unknown | unresolved | `lines` of the dynamic calls |

Unresolved links are nodes, not missing edges: a query that crosses one reports it under `unknowns`
(AGENTS.md: unknown is not "no dependency").

## Blast radius

`blast_radius(changed)` takes line numbers **of the recorded commit** and returns:

- `symbols`: the innermost changed symbols;
- `files`: source files that import a changed file, up to 4 hops, each with its import chain;
- `tests`: tests that executed a changed file or symbol, with the evidence kind;
- `unknowns`: unresolved links on the way, and changed files the graph does not know.

`context(changed)` turns the same result into a short factual text. The optional LLM reviewer
(`codetwin review --llm`) puts it into the prompt, so the model sees real callers and tests instead of
code that only looks similar (graph-based retrieval).

## Unreached code (`codetwin kg unreached`)

Candidates for code nothing reaches, from the same graph. The output says "candidates" because the graph can
show that no link was found, not that none exists ("unknown is not dead"). A source file is listed only when all
of these hold on the recorded commit:

- no file imports it (static);
- no test executed any line of it (runtime; needs a complete recorded run, otherwise nothing is listed);
- no file changed together with it in the history window (co-change);
- it has no unresolved dynamic call itself, and no source file of the project has an unresolved link that could load a
  file by a computed name: `__import__`, `import_module`, `eval`, `exec`, a `require` of a computed path, plugins,
  reflection, or an unparsed file whose imports are unknown. Every kind blocks except `getattr-dynamic`, which is known
  to reach only attributes, so a kind added by a new language adapter blocks by default. Test files do not count.
  The facts record only the called name, so a method such as `redis.eval` counts too. Those files are reported under
  `loaders`, and the files they hold back under `held_back_by_loaders`, so a project with such a call shows why the
  list is empty.

A file whose language no recorded test executed (a runner that produced no coverage report) has no runtime
evidence either way and is listed under `held_back_no_runtime`, not as a candidate; this is a per-language check,
not per project.

The output also says how much evidence stands behind it: `tests_in_run` (a run of a few test files makes many false
candidates) and `history_commits` (0 in a shallow clone: co-change evidence is then missing, and so are links
that history would have shown). Co-change edges need a pair committed together at least twice within the last 300
commits, and commits of more than 30 files are ignored.

Each candidate carries the list of links checked and the symbols the file holds. The graph has no symbol-level call
edges, so a single unused function inside an imported file is not found; only whole files are. Entry points
(`__init__.py`, `__main__.py`, `conftest.py`, `setup.py`, `manage.py`, `wsgi.py`, `asgi.py`) are listed under
`excluded` with the reason, only when they would otherwise be listed. Entry points named in a config or packaging manifest, plugins found by name, feature
flags and other repositories are invisible to the graph, which is why the list is for review and not for deletion.

Not done yet: calibrating the list on history (how many past candidates were touched or used later).

## Why NetworkX on SQLite and not a graph database

See [ADR 0001](adr/0001-knowledge-graph-storage.md). In short: the evidence already lives in a normalized
SQLite schema, the graphs of the repositories we target fit in memory, and the embedded graph database we
considered (Kùzu) was archived in October 2025. GraphML export keeps a path open to Neo4j or another
server if a deployment ever needs one.

Status: built and tested; the paper's evaluation uses the file-level impact graph (`graph/impact.py`), not this graph.
