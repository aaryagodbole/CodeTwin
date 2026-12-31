"""Candidates for code nothing reaches: source files with no link of any kind in the knowledge graph.

These are candidates to look at, never a verdict: "unknown is not dead". The graph has no symbol-level call
edges, so only a whole file can be shown to have no importer; the symbols are listed as what the file holds. A
file is a candidate only if every link that could reach it is absent:

- no file imports it (static),
- no test executed any of its lines (runtime, on the recorded commit),
- no file changed together with it in the history window (co-change),
- it has no unresolved dynamic call itself, and no file of the project calls `__import__`, `importlib.import_module`,
  `eval` or `exec`, which could load it by a computed name.

What the graph cannot see (entry points named in a config file or a packaging manifest, plugins found by name,
feature flags, other repositories, code run by hand) is why the result is a list to review, not to delete.
"""
from __future__ import annotations

import posixpath
from typing import Any

from .graph import KnowledgeGraph
from .schema import EdgeKind, NodeKind

# Unresolved kinds known not to load a file: a computed getattr/setattr/hasattr reaches attributes only.
SAFE_KINDS = {"getattr-dynamic"}
# Files that are entered by the interpreter or a tool rather than by an import.
ENTRY_NAMES = {"__init__.py", "__main__.py", "conftest.py", "setup.py", "manage.py", "wsgi.py", "asgi.py"}
LINKS = ("imports", "covers", "co_changes", "unresolved", "loads_by_name")


def _loaders(kg: KnowledgeGraph) -> list[str]:
    """Source files with an unresolved link of a kind that might load or reach another file: every recorded kind
    except those known to reach only attributes of objects already held (`getattr-dynamic`). A new adapter kind
    (`dynamic-import`, `plugin`, `unparsed`, `unresolved-import`, ...) therefore blocks by default.

    The facts record only the called name, so a method such as `redis.eval` also counts; test files do not (an
    exec in a test helper loads no project module). Such a file is reported, never silently dropped."""
    out = []
    for u in kg.nodes(NodeKind.UNKNOWN):
        key = kg.g.nodes[u]["key"]
        detail = str(kg.g.nodes[u].get("detail", ""))
        kinds = {k.strip() for k in detail[detail.find("(") + 1:detail.rfind(")")].split(",") if k.strip()}
        if kg.file_node(key) == f"{NodeKind.FILE.value}:{key}" and (kinds - SAFE_KINDS or not kinds):
            out.append(key)
    return sorted(out)


def unreached(kg: KnowledgeGraph) -> dict[str, Any]:
    """`{"usable": bool, "reason": str, "candidates": [...], "excluded": [...]}`.

    Without a complete recorded run nothing is known about runtime links, so there are no candidates."""
    if not kg.has_run:
        return {"usable": False, "candidates": [], "excluded": [],
                "reason": "no complete recorded run: runtime links are unknown, so no file can be called unreached"}
    loaders = _loaders(kg)
    # languages that any recorded test executed; a file of another language has no runtime evidence at all
    # (a runner that produced no coverage report records the test with empty coverage)
    covered_ext = {posixpath.splitext(kg.g.nodes[v]["key"])[1] for t in kg.nodes(NodeKind.TEST)
                   for v in kg.neighbours(t, EdgeKind.COVERS) if kg.g.nodes[v]["kind"] == NodeKind.FILE.value}
    held_back_no_runtime: list[str] = []
    excluded: list[dict[str, str]] = [
        {"file": kg.g.nodes[t]["key"], "why": "entered by the interpreter or a tool, not by an import"}
        for t in kg.nodes(NodeKind.TEST) if posixpath.basename(kg.g.nodes[t]["key"]) in ENTRY_NAMES]
    cands: list[dict[str, Any]] = []
    held_back: list[str] = []
    for fid in kg.nodes(NodeKind.FILE):
        path = kg.g.nodes[fid]["key"]
        syms = kg.neighbours(fid, EdgeKind.DEFINES)
        links = (kg.neighbours(fid, EdgeKind.IMPORTS, incoming=True),
                 [t for n in [fid, *syms] for t in kg.neighbours(n, EdgeKind.COVERS, incoming=True)],
                 kg.neighbours(fid, EdgeKind.CO_CHANGES), kg.neighbours(fid, EdgeKind.UNRESOLVED))
        if any(links):
            continue
        if posixpath.basename(path) in ENTRY_NAMES:
            excluded.append({"file": path, "why": "entered by the interpreter or a tool, not by an import"})
        elif posixpath.splitext(path)[1] not in covered_ext:
            held_back_no_runtime.append(path)    # no test of this language produced coverage: runtime links unknown
        elif loaders:
            held_back.append(path)       # would be listed, but a computed-name load somewhere could reach it
        else:
            cands.append({
                "file": path,
                "symbols": sorted(kg.g.nodes[s]["name"] for s in syms),
                "checked": list(LINKS),
                "caveat": "no import, test, co-change or dynamic-call link found; entry points named in config, "
                          "plugins and other repositories are invisible to the graph",
            })
    return {"usable": True, "reason": "", "candidates": cands, "excluded": excluded,
            "loaders": loaders, "held_back_by_loaders": held_back, "held_back_no_runtime": held_back_no_runtime, "tests_in_run": kg.tests_in_run,
            "history_commits": kg.history_commits}
