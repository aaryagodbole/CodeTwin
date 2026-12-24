"""CT009: packages the change adds that do not exist, are very new, or look like a popular name.

Off until `[review.dependencies] registry = true`, because a lookup sends the package name to npm or PyPI and
CodeTwin sends nothing anywhere by default. `CODETWIN_OFFLINE=1` switches it off again without editing the file.
Names matching `ignore` (private packages) are never sent. Findings are at most medium: this check never blocks.
A package the registry gave no clear answer for is named in the review's notes, never reported as missing.
"""
from __future__ import annotations

import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from fnmatch import fnmatchcase

from ...evidence import dependencies as deps
from ...evidence.registry import MISSING, PRESENT, UNVERIFIED, Package, Registry, parse_time, published, similar_popular
from ..context import ReviewContext
from ..model import Finding, Severity

NAME = "dependency_guard"
DEFAULT = True

NEW_DAYS = 7                # default of `min_age_days`: a package or version younger than this is reported
YOUNG_DAYS = 90             # a look-alike name is reported only for a package younger than this ...
FEW_DOWNLOADS = 1000        # ... or with fewer downloads last week: old, used packages can sit one edit apart
MAX_LOOKUPS = 50


def analyze(ctx: ReviewContext) -> list[Finding]:
    base, head = ctx.options.get("history_rev"), ctx.options.get("head_rev")
    if not base:
        return []
    before, after = deps.changed_manifests(ctx.root, base, head)
    if broken := [p for p, text in after.items() if deps.parse_or_none(p, text) is None]:
        ctx.notes.append(f"added dependencies were not checked in manifests that do not parse: {', '.join(broken)}")
    added = deps.added(before, after)
    if not added:
        return []
    cfg = _settings(ctx)
    if cfg.get("registry") is not True or os.environ.get("CODETWIN_OFFLINE", "").lower() in ("1", "true", "yes"):
        ctx.notes.append(f"{len(added)} added dependencies were not checked: registry lookups are off "
                         "([review.dependencies] registry)")
        return []
    added = [d for d in added if not _ignored(d, cfg.get("ignore", []))]
    if len(added) > MAX_LOOKUPS:
        ctx.notes.append(f"only the first {MAX_LOOKUPS} of {len(added)} added dependencies were checked")
        added = added[:MAX_LOOKUPS]

    registry = ctx.options.get("registry") or Registry(ctx.root / ".codetwin" / "registry-cache.json")
    clock: Callable[[], float] = ctx.options.get("clock", time.time)
    now = datetime.fromtimestamp(clock(), UTC)
    min_age = float(cfg.get("min_age_days", NEW_DAYS))
    with ThreadPoolExecutor(8) as ex:
        packages = list(ex.map(lambda d: registry.lookup(d.ecosystem, d.name), added))
    registry.save()

    unverified = [d.name for d, p in zip(added, packages, strict=True) if p.state == UNVERIFIED]
    if unverified:
        ctx.notes.append(f"the registry gave no clear answer for {len(unverified)} added dependencies, so they were "
                         f"not checked: {', '.join(unverified[:10])}")
    out = []
    for dep, pkg in zip(added, packages, strict=True):
        locked = deps.exact_version(dep) or deps.locked_version(dep, lambda p: deps.read_at(ctx.root, head, p))
        if locked and pkg.state == PRESENT and published(pkg, locked)[1] is None:
            ctx.notes.append(f"the registry lists no publish time for {dep.name} {locked}: its age was not checked")
        if f := _judge(dep, pkg, locked, now, min_age):
            out.append(f)
    return out


def _settings(ctx: ReviewContext) -> dict:
    review = ctx.cfg.section("review") if ctx.cfg is not None else {}
    cfg = review.get("dependencies") if isinstance(review, dict) else None
    return cfg if isinstance(cfg, dict) else {}


def _ignored(dep: deps.Dep, patterns: list[str] | str) -> bool:
    """Whether `dep` is a private name. Python names match in PEP 503 form, so `acme-*` covers `Acme_utils` too."""
    norm = deps.pypi_name if dep.ecosystem == deps.PYPI else str
    return any(fnmatchcase(norm(dep.name), norm(p)) for p in ([patterns] if isinstance(patterns, str) else patterns))


def _days(published: str | None, now: datetime) -> float | None:
    t = parse_time(published)
    return (now - t).total_seconds() / 86400 if t else None


def _judge(dep: deps.Dep, pkg: Package, locked: str | None, now: datetime, min_age: float) -> Finding | None:
    """The one finding for an added package, worst problem first, or None."""
    where = "npm" if dep.ecosystem == deps.NPM else "PyPI"
    similar = similar_popular(dep.ecosystem, dep.name)
    alike = f"the name is one typo away from {', '.join(f'`{s}`' for s in similar)}"

    def finding(severity: Severity, title: str, message: str, evidence: list[str], suggestion: str) -> Finding:
        return Finding(rule="CT009", severity=severity, title=title, message=message, path=dep.path,
                       start_line=dep.line or None, evidence=evidence, suggestion=suggestion)

    if pkg.state == UNVERIFIED:
        return None
    if pkg.state == MISSING:
        return finding(
            Severity.MEDIUM, f"`{dep.name}` is not on {where}",
            "The registry has no package with this name. It may be an invented name, a typo, a package its publisher "
            "removed, or a private package. Anyone can register a free name and have it installed here.",
            [f"{where} answered 404 for `{dep.name}`"] + ([alike] if similar else []),
            (f"Did you mean `{similar[0]}`? " if similar else "")
            + "Fix the name, or add a private package to `ignore` in [review.dependencies].")

    age = _days(pkg.created, now)
    version, version_time = published(pkg, locked or pkg.latest or "")
    version_age = _days(version_time, now)
    evidence = []
    if age is not None:
        evidence.append(f"first published {age:.0f} days ago")
    if version and version_age is not None:
        source = "the version this change installs" if locked else "the latest; the manifest gives no exact version"
        evidence.append(f"version {version} ({source}) published {version_age:.0f} days ago")
    if pkg.downloads is not None:
        evidence.append(f"{pkg.downloads:,} downloads last week")
    if pkg.maintainers is not None:
        evidence.append(f"maintainers: {pkg.maintainers}")
    if version in pkg.deprecated:
        evidence.append(f"version {version} is deprecated or yanked")

    if pkg.latest and pkg.latest.endswith("-security"):          # e.g. axois: 0.0.1-security
        return finding(
            Severity.MEDIUM, f"`{dep.name}` was taken over by npm's security team",
            "The latest version is npm's placeholder for a name that was removed for security reasons, often a "
            "malicious look-alike.", evidence + ([alike] if similar else []),
            f"Did you mean `{similar[0]}`?" if similar else "Remove it.")
    if similar and ((age is not None and age < YOUNG_DAYS)
                    or (pkg.downloads is not None and pkg.downloads < FEW_DOWNLOADS)):
        return finding(
            Severity.MEDIUM, f"`{dep.name}` looks like `{similar[0]}`",
            f"The name of this added package is one typo away from a popular one, and the package is new or rarely "
            f"downloaded on {where}. That is how typosquatting packages look.", [alike, *evidence],
            f"Check that you mean `{dep.name}` and not `{similar[0]}`.")
    if age is not None and age < min_age:
        return finding(
            Severity.MEDIUM, f"`{dep.name}` was first published less than {min_age:g} days ago",
            f"The package is brand new on {where}. Malicious packages are usually found and removed within days.",
            evidence, "Check who publishes it and read its source, or wait before adding it.")
    if version_age is not None and version_age < min_age:
        return finding(
            Severity.LOW, f"`{dep.name}` {version} was published less than {min_age:g} days ago",
            "The package is established, but this version is very new. A hijacked release is usually noticed within "
            "days.", evidence, "Pin an older version, or wait a few days.")
    return None
