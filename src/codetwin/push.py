"""Build and upload a decision report to CodeTwin Cloud (docs/cloud.md, "Report format"; docs/data-policy.md).

The report holds identifiers, the decision, test ids with scores and durations, and the report sections that opted
in with ``PUBLISH = True``. It never holds source code, diffs, coverage line maps or git history. ``--dry-run``
prints exactly what would be sent.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__, report, views
from .selection import OUTPUT_SCHEMA
from .store.db import finite_json  # NaN and Infinity -> null: the cloud refuses them

REPORT_SCHEMA = "codetwin.report/v1"
AUDIENCE = "codetwin-cloud"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class PushError(Exception):
    def __init__(self, message: str, status: int | None = None, answer: str = "") -> None:
        super().__init__(message)
        self.status = status      # HTTP status of a refused upload (None: not an HTTP refusal)
        self.answer = answer      # the server's answer to a refused upload (capped)


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    return out.stdout.strip() if out.returncode == 0 else ""


def repository_name(root: Path, env: dict[str, str]) -> str:
    """owner/name: GITHUB_REPOSITORY in Actions, else parsed from the `origin` remote."""
    if env.get("GITHUB_REPOSITORY"):
        return env["GITHUB_REPOSITORY"]
    url = _git(root, "remote", "get-url", "origin")
    # The path after the host: "owner/name" only. A nested path (GitLab groups) is not guessed from its last parts.
    m = re.search(r"^(?:[a-z+]+://[^/]+/|[^@/:]+@[^:/]+[:/])(.+?)(?:\.git)?/?$", url)
    path = m.group(1) if m else ""
    if path.count("/") != 1:
        raise PushError("cannot tell the repository name from the origin remote; pass --repository OWNER/NAME")
    return path


def _pull_request(env: dict[str, str]) -> int | None:
    path = env.get("GITHUB_EVENT_PATH")
    if path and Path(path).is_file():
        try:
            event = json.loads(Path(path).read_text(encoding="utf-8"))
            pr = event.get("pull_request") if isinstance(event, dict) else None
            number = pr.get("number") if isinstance(pr, dict) else None
            return int(number) if isinstance(number, int) and not isinstance(number, bool) and number > 0 else None
        except (ValueError, OSError):
            return None
    return None


def _level(x: Any) -> float | None:
    """An adaptive level as the decision used it: clamped to [0, 1] (the cloud rejects values outside)."""
    v = _finite(x)
    return None if v is None else min(max(v, 0.0), 1.0)


def _finite(x: Any) -> float | None:
    """A number the cloud can store, or None: NaN and Infinity are not valid JSON and are refused there."""
    if x is None or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")   # SHA-1 or SHA-256
MAX_UNSELECTED_TESTS = 500   # keeps a report of a large suite under the cloud's 256 KB limit
MAX_REPORT_BYTES = 250 * 1024  # the cloud refuses more than 256 KB (docs/cloud.md); keep a margin
MAX_REASONS = 200              # the cloud's limit (codetwin.report/v1)
MAX_OUTCOME_FAILING = 500      # keeps outcome.failing small; fit() trims it further if needed


def validate_decision(decision: Any) -> dict:
    """The output of `codetwin select --json`, checked before use; anything else is a PushError."""
    if not isinstance(decision, dict):
        raise PushError("the decision file is not a JSON object from `codetwin select --json`")
    if decision.get("decision") not in ("proceed", "abstain"):
        raise PushError("the decision file has no valid `decision` (proceed or abstain)")
    risk = decision.get("residual_risk")
    if not isinstance(risk, (int, float)) or isinstance(risk, bool) or not 0 <= risk <= 1:
        raise PushError("the decision file has no `residual_risk` between 0 and 1")
    selected = decision.get("selected")
    if not isinstance(selected, list) or not all(isinstance(t, str) for t in selected):
        raise PushError("the decision file's `selected` must be a list of test ids")
    for key, kind in (("reasons", list), ("extras", dict)):
        if decision.get(key) is not None and not isinstance(decision[key], kind):
            raise PushError(f"the decision file's `{key}` must be a {kind.__name__}")
    threshold = decision.get("threshold")
    if threshold is not None and (not isinstance(threshold, (int, float)) or isinstance(threshold, bool)):
        raise PushError("the decision file's `threshold` must be a number")
    schema = decision.get("schema")
    if schema is not None and (not isinstance(schema, int) or isinstance(schema, bool)):
        raise PushError("the decision file's `schema` must be an integer")
    if decision.get("mode") is not None and not isinstance(decision["mode"], str):
        raise PushError("the decision file's `mode` must be a string")
    did = decision.get("decision_id")
    if did is not None and (not isinstance(did, int) or isinstance(did, bool)):
        raise PushError("the decision file's `decision_id` must be an integer or null")
    return decision


def _same_decision(stored: dict, decision: dict) -> bool:
    """Whether a stored decision is the one in the JSON file: same verdict, mode, threshold and selection. (Not
    residual_risk: the JSON rounds it to 4 decimals.)"""
    def close(a: Any, b: Any) -> bool:
        return (a is None and b is None) or (a is not None and b is not None and math.isclose(float(a), float(b)))
    return (stored.get("decision") == decision["decision"] and stored.get("mode") == decision.get("mode")
            and close(stored.get("threshold"), decision.get("threshold"))
            and sorted(stored.get("selected", [])) == sorted(decision["selected"]))


_JOB = re.compile(r"[^A-Za-z0-9_.:/ -]")


def _job(env: dict[str, str]) -> str:
    """The job of the workflow run: CODETWIN_JOB (the Action's `job` input, e.g. with the matrix leg) or GITHUB_JOB.
    Two jobs of one run that both push are then two reports (the cloud's dedup key includes it, #79)."""
    job = (env.get("CODETWIN_JOB") or env.get("GITHUB_JOB") or "").strip()
    return _JOB.sub("-", job)[:100]


def stored_decision(store: Any, decision: dict) -> dict | None:
    """The stored decision the JSON file describes, or None.

    A file from `select --json` 0.3 or later names its decision by `decision_id`; that decision is used when it
    still matches the file (a store that was deleted and recreated reuses ids). An older file has no id: then only
    the newest stored decision can match, compared on its values. A file with `decision_id: null` was never stored."""
    if "decision_id" in decision:
        did = decision["decision_id"]
        # SQLite ids are positive signed 64-bit integers; anything else matches no decision (and a larger int would
        # raise OverflowError in the query).
        stored = store.decision(did, extras=False) if did is not None and 0 < did < 2 ** 63 else None
        return stored if stored is not None and _same_decision(stored, decision) else None
    newest = store.decisions(limit=1)
    return newest[0] if newest and _same_decision(newest[0], decision) else None


def build_report(eng: Any, decision: dict, env: dict[str, str] | None = None,
                 repository: str | None = None) -> dict:
    """The upload body for one decision: `decision` is the output of `codetwin select --json`."""
    decision = validate_decision(decision)
    env = dict(os.environ if env is None else env)
    root = Path(eng.root)
    # Scores and alpha come from the stored decision only when it is the decision of the JSON file; otherwise the
    # report has none rather than another decision's.
    detail = stored_decision(eng.store, decision)
    timing = eng.store.run_timing(detail["base"]) if detail else None    # no coverage lines: cheap on large repos
    durations = timing["durations"] if timing else {}
    scores = eng.store.scores(detail["id"]) if detail else {}
    selected = set(decision["selected"])
    # Every selected test, plus the highest-scored others, so a large suite stays under the upload size limit.
    unselected = sorted((t for t in scores if t not in selected), key=lambda t: (-(_finite(scores[t]) or 0.0), t))
    tests = sorted(selected | set(unselected[:MAX_UNSELECTED_TESTS]))
    published = report.publishable()
    in_actions = env.get("GITHUB_ACTIONS") == "true"
    # Outside CI, the commit `select` evaluated (stored with the decision), not HEAD now: a later commit, or one
    # without the uncommitted edits that were evaluated, would get the decision. In Actions the checkout is the
    # commit that was evaluated.
    evaluated = detail.get("head") if detail else None
    evaluated = evaluated if isinstance(evaluated, str) and _SHA.fullmatch(evaluated) else None
    head = env.get("GITHUB_SHA") if in_actions else (evaluated or _git(root, "rev-parse", "HEAD"))
    if not head:
        raise PushError("cannot tell the head commit (not a git repository?)")
    if in_actions and not env.get("GITHUB_RUN_ID"):
        raise PushError("GITHUB_RUN_ID is not set; cannot identify this workflow run")
    run_info = ({"source": "github-actions", "id": env["GITHUB_RUN_ID"],
                 "attempt": int(env.get("GITHUB_RUN_ATTEMPT", "1") or 1),
                 **({"job": _job(env)} if _job(env) else {})} if in_actions else
                {"source": "cli", "id": _cli_run_id(head, decision), "attempt": 1})
    missed = detail.get("missed") if detail else None
    if missed is None:
        outcome = None
    else:
        failing = eng.store.decision_failures(detail["id"])[:MAX_OUTCOME_FAILING] if missed and detail else []
        outcome = {"missed": bool(missed), "failing": failing}
    numbers = views.run_numbers(timing) if timing else {"test_files": None, "suite_seconds": None}
    return {
        "schema": REPORT_SCHEMA,
        "engine": {"version": __version__, "output_schema": int(decision.get("schema") or OUTPUT_SCHEMA)},
        "repository": repository or repository_name(root, env),
        "commit": {"head": head, "base": detail["base"] if detail else None,
                   "ref": env.get("GITHUB_REF") or _git(root, "rev-parse", "--abbrev-ref", "HEAD") or None,
                   "pull_request": _pull_request(env),
                   # Only when true, so a report of a clean tree is still accepted by a cloud before 0.3.
                   **({"dirty": True} if not in_actions and detail and detail.get("head_dirty") else {})},
        "run": run_info,
        "decision": {
            "decision": decision["decision"],
            "residual_risk": _finite(decision["residual_risk"]) or 0.0,
            "alpha": _finite(detail.get("alpha")) if detail else None,
            # The adaptive level the decision was made at, and the recorded run it compared with: the cloud shows
            # these as `codetwin serve` does (alpha_t, test_files, suite_seconds) instead of guessing them.
            # The stored state is unclamped (AdaptiveLevel.update); the level a decision uses is clamped to [0, 1].
            "alpha_t": _level(detail.get("alpha_t")) if detail else None,
            "test_files": numbers["test_files"],
            "suite_seconds": numbers["suite_seconds"],
            "threshold": _finite(decision.get("threshold")),
            "mode": decision.get("mode") or "",
            "selected": sorted(selected),
            "tests": [{"id": t, "selected": t in selected, "score": _finite(scores.get(t)),
                       "seconds": _finite(durations.get(t))} for t in tests],
            "reasons": _reasons(decision.get("reasons") or []),
            # A section that failed carries {"error": "<exception text>"}: free text that may quote source, so it
            # is never published (docs/data-policy.md).
            "sections": {k: finite_json(v) for k, v in (decision.get("extras") or {}).items()
                         if k in published and isinstance(v, dict) and "error" not in v},
        },
        "outcome": outcome,
    }


def _reasons(reasons: list) -> list[str]:
    """At most MAX_REASONS lines; the rest summed up in the last one (a large refactor can list hundreds)."""
    out = [str(r) for r in reasons]
    if len(out) <= MAX_REASONS:
        return out
    return [*out[:MAX_REASONS - 1], f"... and {len(out) - MAX_REASONS + 1} more"]


def _fit_failing(body: dict, size_fn: Any) -> dict | None:
    """Return a copy of `body` with `outcome.failing` trimmed to fit `MAX_REPORT_BYTES`, or None if even empty fails."""
    outcome = body.get("outcome")
    if not isinstance(outcome, dict) or not outcome.get("failing"):
        return None
    failing = list(outcome["failing"])
    lo, hi = 0, len(failing)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = {**body, "outcome": {**outcome, "failing": failing[:mid]}}
        if size_fn(candidate) <= MAX_REPORT_BYTES:
            lo = mid
        else:
            hi = mid - 1
    trimmed = {**body, "outcome": {**outcome, "failing": failing[:lo]}}
    return trimmed if size_fn(trimmed) <= MAX_REPORT_BYTES else None


def fit(body: dict) -> dict:
    """Shrink the report until it fits the upload limit; the selection and `missed` are never cut.

    Drops unselected rows first, then trims oversized `outcome.failing`, then remaining test rows, then report
    sections (largest first), and finally re-trims `outcome.failing` if sections alone blew the limit."""
    def size(b: dict) -> int:
        return len(json.dumps(b, allow_nan=False).encode())
    if size(body) <= MAX_REPORT_BYTES:
        return body
    d = body["decision"]
    for rows in ([t for t in d["tests"] if t["selected"]], []):
        body = {**body, "decision": {**d, "tests": rows}}
        if size(body) <= MAX_REPORT_BYTES:
            return body
        if (fitted := _fit_failing(body, size)) is not None:
            return fitted
    sections = dict(d.get("sections") or {})
    for name in sorted(sections, key=lambda k: -len(json.dumps(sections[k]))):
        del sections[name]
        body = {**body, "decision": {**body["decision"], "sections": dict(sections)}}
        if size(body) <= MAX_REPORT_BYTES:
            return body
        if (fitted := _fit_failing(body, size)) is not None:
            return fitted
    raise PushError(f"report too large to upload: {len(d['selected'])} selected tests and "
                    f"{len(d.get('reasons') or [])} reasons are over {MAX_REPORT_BYTES // 1024} KB without any rows or sections")


def _cli_run_id(head: str, decision: dict) -> str:
    """A run id for uploads outside CI. The same decision on the same commit gets the same id, so a retry is
    deduplicated; a different decision (or another clone's) gets another id, so it is not discarded as a duplicate."""
    keys = ["decision", "residual_risk", "threshold", "mode", "selected", "reasons"]
    if decision.get("decision_id") is not None:
        # Two stored decisions with the same values are two reports; an older file (no id) keeps its old run id.
        keys.append("decision_id")
    canonical = json.dumps({k: decision.get(k) for k in keys}, sort_keys=True)
    return "cli-" + hashlib.sha256(f"{head}\n{canonical}".encode()).hexdigest()[:20]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect with credentials: urllib would resend the Authorization header, possibly over
    plain HTTP or to another origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        raise PushError(f"refusing to follow a redirect ({code}) to {newurl!r} with credentials")


_opener = urllib.request.build_opener(_NoRedirect)


def check_server(url: str) -> str:
    """HTTPS only, except for a server on this machine (self-hosting, development)."""
    u = urllib.parse.urlparse(url)
    if u.scheme == "https" or (u.scheme == "http" and u.hostname in LOCAL_HOSTS):
        return url.rstrip("/")
    raise PushError(f"refusing to send a report to {url!r}: use https (http only for localhost)")


def github_oidc_token(env: dict[str, str], audience: str = AUDIENCE) -> str:
    """Ask GitHub Actions for an OIDC token (the job needs `permissions: id-token: write`)."""
    url, bearer = env.get("ACTIONS_ID_TOKEN_REQUEST_URL"), env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not bearer:
        raise PushError("no GitHub OIDC token available: give the job `permissions: id-token: write`, "
                        "or pass --token for a self-hosted server")
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}audience={urllib.parse.quote(audience)}",  # noqa: S310  GitHub URL
                                 headers={"Authorization": f"bearer {bearer}"})
    try:
        with _opener.open(req, timeout=15) as r:
            return str(json.loads(r.read())["value"])
    except (urllib.error.URLError, http.client.HTTPException, OSError, KeyError, TypeError, ValueError) as e:
        raise PushError(f"could not get a GitHub OIDC token: {e}") from None


def send(server: str, body: dict, token: str, timeout: float = 20) -> dict:
    data = json.dumps(body, allow_nan=False).encode()   # the cloud refuses NaN and Infinity
    req = urllib.request.Request(f"{check_server(server)}/api/v1/reports", data=data, method="POST",  # noqa: S310
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                                          "User-Agent": f"codetwin/{__version__}"})
    try:
        with _opener.open(req, timeout=timeout) as r:  # scheme checked by check_server
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        try:
            answer = e.read(64 * 1024).decode(errors="replace")
        except (http.client.HTTPException, OSError):          # the error body itself was cut off
            answer = "(no readable answer)"
        raise PushError(f"upload refused ({e.code}): {answer[:500]}", status=e.code, answer=answer) from None
    except urllib.error.URLError as e:
        raise PushError(f"cannot reach {server}: {e.reason}") from None
    except (http.client.HTTPException, OSError) as e:      # e.g. IncompleteRead: the answer was cut off
        raise PushError(f"incomplete answer from {server}: {type(e).__name__}") from None
    try:
        answer = json.loads(raw or b"{}")
    except ValueError:
        raise PushError(f"the server's answer is not JSON (status {status})") from None
    if not isinstance(answer, dict) or not isinstance(answer.get("id"), int) or not isinstance(
            answer.get("created"), bool):
        raise PushError(f"unexpected answer from the server (status {status}): expected an id and created flag")
    # Not retried here: the upload may already be stored; the next run's push is deduplicated by run id.
    return {"status": status, **answer}


# Fields a cloud from an earlier release does not know (`extra="forbid"` refuses them with 422). Each is extra
# detail, not the decision, so a report without them is still correct (#110).
OPTIONAL_FIELDS = frozenset({("decision", "alpha_t"), ("decision", "test_files"), ("decision", "suite_seconds"),
                             ("commit", "dirty"), ("run", "job")})


def send_compatible(server: str, body: dict, token: str, timeout: float = 20) -> tuple[dict, list[str]]:
    """`send`, and when the cloud refuses the report only because it does not know some of OPTIONAL_FIELDS (an older
    cloud), send it once more without them. Returns the answer and the dropped fields ('decision.alpha_t', ...)."""
    try:
        return send(server, body, token, timeout), []
    except PushError as e:
        unknown = _unknown_optional_fields(e)
        if not unknown:
            raise
    slim = {**body}
    for part, key in unknown:
        if isinstance(slim.get(part), dict):
            slim[part] = {k: v for k, v in slim[part].items() if k != key}
    return send(server, slim, token, timeout), [f"{p}.{k}" for p, k in sorted(unknown)]


def _unknown_optional_fields(e: PushError) -> set[tuple[str, str]]:
    """The OPTIONAL_FIELDS a 422 names as not permitted, or an empty set when it names anything else too."""
    if e.status != 422:
        return set()
    try:
        errors = json.loads(e.answer).get("detail")
    except (ValueError, AttributeError):
        return set()
    if not isinstance(errors, list) or not errors:
        return set()
    out: set[tuple[str, str]] = set()
    for err in errors:
        if not isinstance(err, dict) or err.get("type") != "extra_forbidden":
            return set()
        loc = tuple(str(x) for x in (err.get("loc") or ()))
        if loc[:1] == ("body",):        # FastAPI's own validation prefixes "body"; CodeTwin Cloud does not
            loc = loc[1:]
        if len(loc) != 2 or loc not in OPTIONAL_FIELDS:
            return set()
        out.add((loc[0], loc[1]))
    return out
