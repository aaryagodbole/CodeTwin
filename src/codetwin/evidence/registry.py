"""Package registry lookups (npm, PyPI) and the look-alike check, for the dependency guard.

A lookup ends in one of three states, because "the registry did not say" must never read as "does not exist":

- ``present``: the registry answered with the package;
- ``missing``: the registry itself says so: a 404, or npm's record of a package that was unpublished;
- ``unverified``: anything else (no network, timeout, 429, 5xx, a redirect, a malformed answer).

Only the package name leaves the machine. Lookups happen only when the caller asks for them (off by default, see
`review/analyzers/dependency_guard.py`), go to a fixed list of hosts over HTTPS and follow no redirects. Names come
from a pull request, so they are checked against the registry's own naming rules before they become part of a URL.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from .. import __version__
from .dependencies import NPM, PYPI, pypi_name
from .popular_packages import NPM_POPULAR, PYPI_POPULAR

PRESENT, MISSING, UNVERIFIED = "present", "missing", "unverified"
MAX_BYTES = 32 * 1024 * 1024                # a full npm document can be several MB
TTL = {PRESENT: 24 * 3600, MISSING: 3600}   # a missing name may be published any minute: ask again sooner
_NPM_NAME = re.compile(r"^(@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*$")
_PYPI_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")

Fetch = Callable[[str], tuple[int, bytes]]  # url -> (HTTP status, body); raises OSError when there is no answer


@dataclass
class Package:
    ecosystem: str
    name: str
    state: str
    created: str | None = None                                  # ISO time of the first publish
    latest: str | None = None
    versions: dict[str, str] = field(default_factory=dict)       # version -> ISO time it was published
    deprecated: list[str] = field(default_factory=list)          # versions deprecated (npm) or yanked (PyPI)
    maintainers: int | None = None                               # npm only; PyPI's JSON has no such list
    downloads: int | None = None                                 # last week; None = not known
    note: str = ""                                               # why it is unverified, or how the registry said "missing"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def http_get(url: str, timeout: float = 10.0) -> tuple[int, bytes]:
    """The default `Fetch`: one GET, no redirects, no credentials, bounded size."""
    if not url.startswith("https://"):
        raise OSError("only https lookups are allowed")
    headers = {"Accept": "application/json", "User-Agent": f"codetwin/{__version__}"}
    req = urllib.request.Request(url, headers=headers)  # noqa: S310 - https only, checked above
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            body = r.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise OSError("answer too large")
            return r.status, body
    except urllib.error.HTTPError as e:
        return e.code, b""
    except http.client.HTTPException as e:                       # a truncated or garbled answer; not an OSError
        raise OSError(f"{type(e).__name__}: {e}") from e


def parse_time(value: object) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None


def published(pkg: Package, version: str) -> tuple[str, str | None]:
    """(the registry's spelling of `version`, when it was published). PyPI treats 2.3 and 2.3.0 as one version."""
    if version not in pkg.versions and pkg.ecosystem == PYPI:
        def norm(v: str) -> str:
            return re.sub(r"(\.0)+$", "", v.lower().removeprefix("v"))
        version = next((v for v in pkg.versions if norm(v) == norm(version)), version)
    return version, pkg.versions.get(version)


def default_cache() -> Path | None:
    """The cache lives in the user's own cache folder, never in the checkout: a pull request could commit a cache
    file that answers for the registry, or a symlink that sends the write somewhere else."""
    try:
        return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "codetwin" / "registry.json"
    except RuntimeError:                                         # no home folder: work without a cache
        return None


class Registry:
    """Lookups with a small on-disk cache. `fetch` and `clock` are replaceable, so tests need no network."""

    def __init__(self, cache: Path | None = None, fetch: Fetch = http_get, clock: Callable[[], float] = time.time) -> None:
        self._path, self._fetch, self._clock = cache, fetch, clock
        self._entries: dict[str, dict] = {}
        self._dirty = False
        if cache is not None:
            try:
                data = json.loads(cache.read_text(encoding="utf-8"))
                entries = data.get("entries") if isinstance(data, dict) and data.get("schema") == 1 else None
                self._entries = entries if isinstance(entries, dict) else {}
            except (OSError, ValueError):
                pass                                             # no cache yet, or a damaged one: start empty

    def lookup(self, ecosystem: str, name: str) -> Package:
        name = pypi_name(name) if ecosystem == PYPI else name
        key = f"{ecosystem}:{name}"
        if cached := self._cached(key):
            return cached
        if not (_PYPI_NAME if ecosystem == PYPI else _NPM_NAME).match(name):
            return Package(ecosystem, name, UNVERIFIED, note="not a valid name on the registry")
        try:
            pkg = self._npm(name) if ecosystem == NPM else self._pypi(name)
        except (OSError, ValueError, TypeError, AttributeError) as e:
            return Package(ecosystem, name, UNVERIFIED, note=f"{type(e).__name__}: {e}"[:200])
        # Without download numbers the answer is incomplete: ask again next time instead of keeping it for a day.
        if pkg.state == MISSING or (pkg.state == PRESENT and pkg.downloads is not None):
            self._entries[key] = {"at": self._clock(), "package": asdict(pkg)}
            self._dirty = True
        return pkg

    def save(self) -> None:
        """Write the cache if a lookup added to it. A read-only folder is not an error."""
        if self._path is None or not self._dirty:
            return
        now = self._clock()
        keep = {k: e for k, e in self._entries.items() if self._fresh(e, now)}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent, delete=False) as tmp:
                json.dump({"schema": 1, "entries": keep}, tmp)   # an own file: two reviews can save at once
            os.replace(tmp.name, self._path)
        except OSError:
            pass       # the cache only saves lookups; without it the next review asks the registry again

    # ------------------------------------------------------------------ internals
    @staticmethod
    def _fresh(entry: object, now: float) -> bool:
        try:
            return 0 <= now - entry["at"] < TTL[entry["package"]["state"]]        # type: ignore[index]
        except (KeyError, TypeError):
            return False

    def _cached(self, key: str) -> Package | None:
        entry = self._entries.get(key)
        if entry is None or not self._fresh(entry, self._clock()):
            return None
        try:
            return Package(**entry["package"])
        except TypeError:                                        # written by another version
            return None

    def _json(self, url: str) -> tuple[int, Any]:
        status, body = self._fetch(url)
        return status, json.loads(body) if status == 200 else None

    def _npm(self, name: str) -> Package:
        # The full document: the abbreviated one has neither `time` nor `maintainers`. `@scope/pkg` needs %2F.
        path = urllib.parse.quote(name, safe="@")
        status, doc = self._json(f"https://registry.npmjs.org/{path}")
        if status == 404:
            return Package(NPM, name, MISSING)
        if status != 200 or not isinstance(doc, dict):
            return Package(NPM, name, UNVERIFIED, note=f"registry answered HTTP {status}")
        times = doc.get("time") or {}
        if "unpublished" in times:
            return Package(NPM, name, MISSING, note="npm lists it as unpublished")
        latest = (doc.get("dist-tags") or {}).get("latest")
        if not isinstance(latest, str):
            return Package(NPM, name, UNVERIFIED, note="the registry's answer has no latest version")
        versions = doc.get("versions") or {}
        return Package(
            NPM, name, PRESENT, created=times.get("created"), latest=latest,
            versions={v: t for v, t in times.items() if v not in ("created", "modified") and isinstance(t, str)},
            deprecated=[v for v, d in versions.items() if isinstance(d, dict) and d.get("deprecated")],
            maintainers=len(doc["maintainers"]) if isinstance(doc.get("maintainers"), list) else None,
            downloads=self._downloads(f"https://api.npmjs.org/downloads/point/last-week/{path}", ("downloads",)))

    def _pypi(self, name: str) -> Package:
        status, doc = self._json(f"https://pypi.org/pypi/{name}/json")
        if status == 404:
            return Package(PYPI, name, MISSING)
        if status != 200 or not isinstance(doc, dict):
            return Package(PYPI, name, UNVERIFIED, note=f"registry answered HTTP {status}")
        latest = (doc.get("info") or {}).get("version")
        if not isinstance(latest, str):
            return Package(PYPI, name, UNVERIFIED, note="the registry's answer has no latest version")
        versions: dict[str, str] = {}
        yanked = []
        for version, files in (doc.get("releases") or {}).items():
            uploads = sorted(f["upload_time_iso_8601"] for f in files or [] if f.get("upload_time_iso_8601"))
            if uploads:
                versions[version] = uploads[0]
                if all(f.get("yanked") for f in files):
                    yanked.append(version)
        return Package(                                          # PyPI has no "created": the first upload is it
            PYPI, name, PRESENT, created=min(versions.values(), default=None),
            latest=latest, versions=versions, deprecated=yanked,
            downloads=self._downloads(f"https://pypistats.org/api/packages/{name}/recent", ("data", "last_week")))

    def _downloads(self, url: str, keys: tuple[str, ...]) -> int | None:
        """Last week's downloads; None when the statistics service does not answer (it is often behind, or 429)."""
        try:
            status, value = self._json(url)
            for k in keys:
                value = value[k]
            return value if status == 200 and isinstance(value, int) else None
        except (OSError, ValueError, TypeError, KeyError):
            return None


# ---------------------------------------------------------------------- look-alikes
def one_edit_apart(a: str, b: str) -> bool:
    """Damerau-Levenshtein distance of exactly 1: one character added, removed or replaced, or two neighbours
    swapped (`reqeusts`), which plain edit distance would count as two."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) < len(b):
        return a[i:] == b[i + 1:]
    return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


@lru_cache(maxsize=4)
def _popular_by_length(ecosystem: str) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for name in sorted(PYPI_POPULAR if ecosystem == PYPI else NPM_POPULAR):
        out.setdefault(len(name), []).append(name)
    return out


def similar_popular(ecosystem: str, name: str) -> list[str]:
    """Popular packages whose name is one typo away from `name`; [] when `name` is itself a popular package.

    Python names are compared in PEP 503 form, so `typing_extensions` is `typing-extensions` and not a look-alike.
    npm does not fold separators: `lodash-debounce` and `lodash.debounce` are two packages, and that is a hit.
    Names under four characters are skipped: almost any two of them are one edit apart."""
    name = pypi_name(name) if ecosystem == PYPI else name
    if len(name) < 4 or name in (PYPI_POPULAR if ecosystem == PYPI else NPM_POPULAR):
        return []
    buckets = _popular_by_length(ecosystem)
    return [p for n in (len(name) - 1, len(name), len(name) + 1) for p in buckets.get(n, []) if one_edit_apart(name, p)]
