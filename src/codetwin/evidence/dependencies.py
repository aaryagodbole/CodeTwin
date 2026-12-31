"""Dependencies a change adds, read from package manifests (npm and Python).

Only names are compared: a dependency counts as added when its name is in the manifest after the change and not
before. A version bump of an existing dependency is not "added" (that is the upgrade-impact question).

Supported manifests: `package.json`; `requirements*.txt` / `*-requirements.txt`; `pyproject.toml` (PEP 621
`dependencies`, `optional-dependencies`, PEP 735 `dependency-groups`, and Poetry's dependency tables). Names that
do not come from the public registry (git, URL, path, workspace and `npm:` alias specs) are skipped: there is
nothing to look up for them.
"""
from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .diff import git

NPM, PYPI = "npm", "pypi"
_NPM_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies")
_REQ_NAME = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(\[[^\]]*\])?\s*(.*)$")
_NPM_EXACT = re.compile(r"^=?v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?)$")
_PY_EXACT = re.compile(r"^===?\s*([0-9][0-9A-Za-z.!+_-]*)$")
_NPM_NOT_REGISTRY = ("file:", "link:", "git", "http:", "https:", "github:", "gitlab:", "bitbucket:", "workspace:",
                     "npm:", "portal:", "patch:")


@dataclass(frozen=True)
class Dep:
    ecosystem: str          # "npm" | "pypi"
    name: str               # as written in the manifest
    spec: str               # version constraint as written ("" if none)
    path: str               # manifest, relative to the repository root
    line: int               # 1-based line of the declaration in the manifest after the change (0: not found)


def ecosystem_of(path: str) -> str | None:
    """"npm" or "pypi" if `path` is a manifest this module reads, else None."""
    name = PurePosixPath(path).name.lower()
    if name == "package.json":
        return NPM
    if name == "pyproject.toml" or (name.endswith(".txt") and "requirements" in name):
        return PYPI
    return None


def pypi_name(name: str) -> str:
    """PEP 503 normal form: lowercase, runs of `-`, `_` and `.` become one `-`."""
    return re.sub(r"[-_.]+", "-", name).lower()


def parse(path: str, text: str) -> list[Dep]:
    """Registry dependencies declared in one manifest. A manifest that does not parse yields none."""
    return parse_or_none(path, text) or []


def parse_or_none(path: str, text: str) -> list[Dep] | None:
    """Like `parse`, but None for a manifest that does not parse, so the caller can say it was not checked."""
    kind = ecosystem_of(path)
    text = text.removeprefix("\ufeff")                             # a byte order mark, common on Windows
    try:
        if kind == NPM:
            return _package_json(path, text)
        if kind == PYPI:
            return _pyproject(path, text) if path.lower().endswith(".toml") else _requirements(path, text)
    except (ValueError, TypeError, AttributeError):
        return None       # a half-written manifest: do not guess (tomllib and json errors are ValueErrors)
    return []


def added(before: dict[str, str], after: dict[str, str]) -> list[Dep]:
    """Dependencies in the manifests `after` (path -> text) whose names no manifest in `before` has, so moving a
    dependency from requirements.txt to pyproject.toml does not add it."""
    seen = {_key(d) for path, text in before.items() for d in parse(path, text)}
    out = []
    for path, text in sorted(after.items()):
        for d in parse(path, text):
            if _key(d) not in seen:
                seen.add(_key(d))
                out.append(d)
    return out


def changed_manifests(root: Path, base: str, head: str | None) -> tuple[dict[str, str], dict[str, str]]:
    """(before, after): text of every manifest that differs between `base` and `head` (None: the working tree,
    with untracked files)."""
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    paths = git(root, "diff", "--name-only", "--no-renames", "-z", base, *([head] if head else []), "--").split("\0")
    if head is None:
        paths += git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    for path in paths:
        if ecosystem_of(path) is None or "node_modules" in PurePosixPath(path).parts:
            continue
        if (text := read_at(root, base, path)) is not None:
            before[path] = text
        if (text := read_at(root, head, path)) is not None:
            after[path] = text
    return before, after


def read_at(root: Path, rev: str | None, path: str) -> str | None:
    """Text of `path` at a commit, or in the working tree when `rev` is None; None if it is not there."""
    try:
        return git(root, "show", f"{rev}:{path}") if rev else (root / path).read_text(encoding="utf-8")
    except (RuntimeError, OSError, UnicodeDecodeError):
        return None


def _key(d: Dep) -> tuple[str, str]:
    return d.ecosystem, pypi_name(d.name) if d.ecosystem == PYPI else d.name


def _find_line(lines: list[str], pattern: str, start: int = 0) -> int:
    rx = re.compile(pattern, re.IGNORECASE)
    for i in range(start, len(lines)):
        if rx.search(lines[i]):
            return i + 1
    return 0


def _package_json(path: str, text: str) -> list[Dep]:
    data = json.loads(text)
    if not isinstance(data, dict):
        return []
    lines = text.splitlines()
    out = []
    for section in _NPM_SECTIONS:
        deps = data.get(section)
        if not isinstance(deps, dict):
            continue
        head = _find_line(lines, rf'"{section}"\s*:')
        for name, spec in deps.items():
            spec = spec if isinstance(spec, str) else ""
            if spec.strip().lower().startswith(_NPM_NOT_REGISTRY) or "/" in spec.split("@")[0]:
                continue
            line = _find_line(lines, rf'"{re.escape(name)}"\s*:', max(head - 1, 0))
            out.append(Dep(NPM, name, spec.strip(), path, line))
    return out


def _pep508(path: str, requirement: str, line: int) -> Dep | None:
    requirement = re.split(r";|\s--", requirement, maxsplit=1)[0].strip()     # drop the marker, pip's --hash
    if not requirement or "@" in requirement or "://" in requirement:
        return None                                                # `name @ url`: not the registry
    m = _REQ_NAME.match(requirement)
    if m is None or "/" in requirement or requirement.lower().endswith((".whl", ".zip", ".tar.gz")):
        return None                                                # a local path or archive
    spec = m[3].strip().strip("()").replace(" ", "")
    return Dep(PYPI, m[1], spec, path, line)


def _requirements(path: str, text: str) -> list[Dep]:
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        entry = re.sub(r"(^|\s)#.*$", "", raw).strip().rstrip("\\").strip()
        if not entry or entry.startswith("-") or entry.startswith(("git+", ".", "/")) or "://" in entry:
            continue                                               # options, includes, editable and URL installs
        if d := _pep508(path, entry, i):
            out.append(d)
    return out


def _pyproject(path: str, text: str) -> list[Dep]:
    data = tomllib.loads(text)
    lines = text.splitlines()
    out: list[Dep] = []
    # Names with a workspace, path, git or private-index source (uv, Poetry), whichever table also lists them
    private = {pypi_name(n) for n in ((data.get("tool") or {}).get("uv") or {}).get("sources") or {}}

    def requirement_list(items: object, header: str) -> None:
        start = max(_find_line(lines, header) - 1, 0)
        for item in items if isinstance(items, list) else []:
            if isinstance(item, str):
                name = _REQ_NAME.match(item.split(";", 1)[0].strip())
                line = _find_line(lines, rf'["\']{re.escape(name[1])}(?![\w.-])', start) if name else 0
                if d := _pep508(path, item, line):
                    out.append(d)

    project = data.get("project") or {}
    requirement_list(project.get("dependencies"), r"^\s*dependencies\s*=")
    for group in (project.get("optional-dependencies") or {}).values():
        requirement_list(group, r"optional-dependencies")
    for group in (data.get("dependency-groups") or {}).values():
        requirement_list(group, r"dependency-groups")

    poetry = (data.get("tool") or {}).get("poetry")
    tables = []
    if isinstance(poetry, dict):
        tables.append(poetry.get("dependencies"))
        tables.append(poetry.get("dev-dependencies"))
        for g in (poetry.get("group") or {}).values():
            tables.append(g.get("dependencies") if isinstance(g, dict) else None)
    for table in tables:
        for name, spec in (table or {}).items():
            if name.lower() == "python":
                continue
            if isinstance(spec, dict):
                if any(k in spec for k in ("git", "path", "url", "file", "source")):
                    private.add(pypi_name(name))
                    continue
                spec = spec.get("version", "")
            spec = spec.strip() if isinstance(spec, str) else ""
            if re.fullmatch(r"\d[\w.!+-]*", spec):
                spec = f"=={spec}"                                 # Poetry: a bare version is an exact pin
            line = _find_line(lines, rf"^\s*[\"']?{re.escape(name)}[\"']?\s*=")
            out.append(Dep(PYPI, name, spec, path, line))
    return [d for d in out if pypi_name(d.name) not in private]


def exact_version(dep: Dep) -> str | None:
    """The version a constraint names exactly (`==1.2.3`, `1.2.3`), or None for a range or no constraint."""
    spec = dep.spec.strip()
    m = (_NPM_EXACT if dep.ecosystem == NPM else _PY_EXACT).match(spec)
    return m[1] if m else None


def locked_versions(dep: Dep, read: Callable[[str], str | None]) -> list[str]:
    """The versions a lockfile resolves `dep` to: package-lock.json, poetry.lock or uv.lock, next to the manifest
    or in the nearest parent folder (workspaces). Several when a Python lockfile holds one per environment.
    `read` returns the text of a repository path, or None."""
    names = ("package-lock.json",) if dep.ecosystem == NPM else ("poetry.lock", "uv.lock")
    folder = PurePosixPath(dep.path).parent
    for parent in (folder, *folder.parents):
        for name in names:
            text = read(str(parent / name))
            try:
                found = _locked(dep, text, folder.relative_to(parent)) if text else []
            except (ValueError, TypeError, AttributeError):
                found = []                                         # a damaged lockfile resolves nothing
            if versions := [v for v in found if isinstance(v, str) and v]:
                return list(dict.fromkeys(versions))
    return []


def _locked(dep: Dep, text: str, folder: PurePosixPath) -> list[object]:
    """`folder` is the manifest's folder as seen from the lockfile ("." when they are side by side)."""
    if dep.ecosystem == NPM:
        data = json.loads(text)
        packages = data.get("packages") or {}
        # A workspace whose version differs from the hoisted one has its own node_modules entry.
        pkg = packages.get(str(folder / "node_modules" / dep.name)) or packages.get(f"node_modules/{dep.name}") \
            or (data.get("dependencies") or {}).get(dep.name) or {}                       # lockfile v1
        return [pkg.get("version")]
    return [pkg.get("version") for pkg in tomllib.loads(text).get("package", [])
            if pypi_name(pkg.get("name", "")) == pypi_name(dep.name)]
