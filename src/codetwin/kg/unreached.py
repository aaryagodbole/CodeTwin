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

# Dynamic-call kinds (evidence/static.py) that can load any module by a computed name.
LOADS_BY_NAME = ("__import__", "import_module", "eval", "exec")
# Files that are entered by the interpreter or a tool rather than by an import.
ENTRY_NAMES = {"__init__.py", "__main__.py", "conftest.py", "setup.py", "manage.py", "wsgi.py", "asgi.py"}
LINKS = ("imports", "covers", "co_changes", "unresolved", "loads_by_name")


def _loaders(kg: KnowledgeGraph) -> list[str]:
    """Files whose dynamic calls could load a module by a computed name."""
    out = []
    for u in kg.nodes(NodeKind.UNKNOWN):
        key = kg.g.nodes[u]["key"]
        # a test helper's exec/eval does not load project modules; the static facts record only the called name,
        # so a method such as `redis.eval` also counts here (conservative: it is reported, never silently dropped)
        if kg.file_node(key) == f"{NodeKind.FILE.value}:{key}" and \
                any(k in str(kg.g.nodes[u].get("detail", "")) for k in LOADS_BY_NAME):
            out.append(key)
    return sorted(out)


def unreached(kg: KnowledgeGraph) -> dict[str, Any]:
    """`{"usable": bool, "reason": str, "candidates": [...], "excluded": [...]}`.

    Without a complete recorded run nothing is known about runtime links, so there are no candidates."""
    if not kg.has_run:
        return {"usable": False, "candidates": [], "excluded": [],
                "reason": "no complete recorded run: runtime links are unknown, so no file can be called unreached"}
    loaders = _loaders(kg)
    cands: list[dict[str, Any]] = []
    held_back: list[str] = []
    excluded: list[dict[str, str]] = []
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
            "loaders": loaders, "held_back_by_loaders": held_back, "tests_in_run": kg.tests_in_run,
            "history_commits": kg.history_commits}
