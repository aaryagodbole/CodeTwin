"""FastAPI application. GET endpoints only read evidence. The POST endpoints are actions a person starts from the
dashboard, each the same as a CLI command: review (like `codetwin review`, stores its decision), weakcheck (runs
tests against mutants, stores nothing) and ask (sends the page's evidence to the configured LLM, stores nothing)."""
from __future__ import annotations

import ipaddress
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__, views
from ..commands.graph import build as build_view
from ..commands.graph import parse_lines
from ..commands.weakcheck import DEFAULT_TIMEOUT
from ..engine import Engine
from ..graph.impact import build_graph
from ..graph.view import label
from ..risk import replay
from ..savings import savings


def _engine(request: Request) -> Iterator[Engine]:
    """Fresh engine per request (always reads the current evidence), closed when the request ends."""
    with Engine(request.app.state.root) as eng:
        yield eng


Eng = Annotated[Engine, Depends(_engine)]

_clean_decision = views.decision_row      # kept for callers of the old name


def _ref(base: str | None) -> str | None:
    """A commit given by the browser. git would read a value starting with '-' as an option (e.g. --output=FILE)."""
    if base is not None and (base.startswith("-") or "\0" in base):
        raise HTTPException(400, f"not a commit: {base!r}")
    return base


class BaseRequest(BaseModel):
    base: str | None = None             # commit to compare with (default: latest recorded run); checked by _ref


class WeakRequest(BaseRequest):
    timeout: int = Field(DEFAULT_TIMEOUT, ge=10, le=1800)   # seconds per test run, as `codetwin weakcheck --timeout`


class RunRequest(BaseModel):
    # the selector may return every test file of a project on abstention, so the limit is a guard, not a batch size
    tests: list[str] = Field(min_length=1, max_length=10_000)


class SampleRequest(BaseModel):
    action: Literal["apply", "undo"]


class ReviewRequest(BaseRequest):
    llm: bool = False                   # add advisory comments from the configured LLM


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    page: str = Field("", max_length=200)
    context: dict | list | None = None  # the evidence the page shows
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


ASK_SYSTEM = (
    "You are CodeTwin AI, the assistant inside the CodeTwin dashboard. CodeTwin picks which tests a code change "
    "needs, states the risk left after skipping the others (residual risk, kept at a target miss rate by "
    "calibration), abstains (runs more tests) when its evidence is too weak, follows a change into other "
    "repositories, and checks whether tests would notice a fault (extreme mutation). Answer the user's question "
    "using only the evidence JSON given for the current page and the project summary. If the evidence does not "
    "contain the answer, say so and say which CodeTwin page or command would show it. Never invent files, tests, "
    "numbers or line numbers. Write for someone who is not a testing expert: short, plain words, explain a term "
    "the first time you use it. Use at most 8 sentences or a short list. Use Markdown for code names."
)


def _symbol_tests(symbols: list, base_symbols: list, covered: dict, path: str) -> list[set[str] | None]:
    """Tests that ran each current symbol at the recorded commit. Recorded coverage is in the recorded commit's line
    numbers, so each symbol is matched by name and kind to its range there; None if it did not exist then."""
    then = {(s[0], s[1]): set(range(s[2], s[3] + 1)) for s in base_symbols}
    out: list[set[str] | None] = []
    for name, kind, _start, _end in symbols:
        span = then.get((name, kind))
        out.append(None if span is None else {t for t, files in covered.items() if span & set(files.get(path, []))})
    return out


def _source_files(eng: Engine) -> list[dict]:
    """Per source file (test code left out): lines, functions, functions a recorded test runs, tests, importers."""
    facts = eng.facts_now()
    base = eng.store.latest_run_sha()
    run = eng.store.get_run(base) if base else None
    tests = set(eng.tests_now()) | (set(run.durations) if run else set())
    covered = run.covered if run else {}
    static_base = eng.store.get_static(base) if base else {}
    g = build_graph(facts, run)
    root = Path(eng.root)
    files = []
    for path, ff in sorted(facts.items()):
        if path in tests or eng.lang.is_test(path):
            continue                        # test code, as the project's language adapter classifies it
        try:
            n_lines = sum(1 for _ in (root / path).open(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        fns = [s for s in ff.symbols if s[1] in ("function", "method")]
        run_by = {t for t, fl in covered.items() if fl.get(path)}
        base_ff = static_base.get(path)
        tested = sum(1 for ts in _symbol_tests(fns, base_ff.symbols if base_ff else [], covered, path) if ts)
        importers = {u for u, _, d in g.in_edges(path, data=True) if d["type"] == "static"} if path in g else set()
        files.append({"path": path, "lines": n_lines, "functions": len(fns), "tested_functions": tested,
                      "tests": len(run_by), "importers": len(importers)})
    return files


def _coupled(sources: set[str], commits: list[set[str]], top: int = 10) -> list[dict]:
    """Pairs of source files that history changes together (the rule behind review finding CT008), strongest first.
    Coupling is asymmetric; a pair is shown in its stronger direction."""
    from ..review.analyzers.forgotten_change import partners
    best: dict[frozenset, dict] = {}
    for a in sorted(sources):
        for b, n, m in partners(commits, {a}).get(a, []):
            if b not in sources:
                continue
            row = {"file": a, "partner": b, "together": n, "commits": m, "confidence": round(n / m, 3)}
            key = frozenset((a, b))
            if key not in best or (row["confidence"], n) > (best[key]["confidence"], best[key]["together"]):
                best[key] = row
    return sorted(best.values(), key=lambda x: (-x["confidence"], -x["together"], x["file"]))[:top]


def _is_local_host(host: str, allowed: tuple[str, ...] = ()) -> bool:
    """localhost or an IP address, with or without a port (IPv6 in brackets): a name an attacker's DNS cannot point
    at this machine."""
    try:
        name = urlsplit("//" + host).hostname or ""
    except ValueError:
        return False
    if name == "localhost" or name in {a.lower() for a in allowed}:
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def create_app(root: str | Path = ".", static_dir: str | Path | None = None,
               allowed_hosts: tuple[str, ...] = ()) -> FastAPI:
    """`allowed_hosts`: host names (without port) under which this server's own page may POST, besides localhost and
    IP addresses, e.g. devbox.local or a reverse proxy's name (`serve --allow-host`)."""
    app = FastAPI(title="CodeTwin AI", version=__version__, docs_url="/api/docs", openapi_url="/api/openapi.json")
    # the Next.js dev server runs on another port during development
    dev_origins = ["http://localhost:3000", "http://127.0.0.1:3000"]

    @app.middleware("http")
    async def same_origin_posts(request: Request, call_next):
        """A page open in the browser must not be able to start a selection, run tests or edit a file: a POST that
        names an Origin is refused unless it is the dev dashboard or this server's own page, reached by an IP address
        or localhost (a made-up host name can be pointed at 127.0.0.1 by an attacker: DNS rebinding; an IP cannot).
        Calls with no Origin (curl, the CLI, scripts) are not browser pages and pass."""
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and origin not in dev_origins and not (
                origin.split("://", 1)[-1] == request.headers.get("host")
                and _is_local_host(request.headers.get("host", ""), allowed_hosts)):
            return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
        return await call_next(request)

    app.add_middleware(CORSMiddleware, allow_origins=dev_origins, allow_methods=["GET", "POST"], allow_headers=["*"])

    app.state.root = root

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    @app.get("/api/summary")
    def summary(eng: Eng) -> dict:
        return views.summary(eng)

    @app.get("/api/llm")
    def llm_status(eng: Eng) -> dict:
        """Whether LLM explanations are available (which providers have keys); never returns the keys."""
        from ..llm import client_from_config
        return client_from_config(eng.cfg).status()

    @app.get("/api/decisions")
    def decisions(eng: Eng, limit: int = Query(100, ge=1, le=1000)) -> list[dict]:
        return [views.decision_row(d) for d in eng.store.decisions(limit)]

    @app.get("/api/decisions/{decision_id}")
    def decision_detail(eng: Eng, decision_id: int) -> dict:
        """One decision by id, including selection, reasons, per-test risk scores and outcome."""
        d = views.decision_detail(eng.store, decision_id)
        if d is None:
            raise HTTPException(404, f"decision {decision_id} not found")
        return d

    @app.get("/api/runs")
    def runs(eng: Eng, limit: int = Query(100, ge=1, le=1000)) -> list[dict]:
        """Recorded test runs, newest first (`covered_files` counts distinct source files in per-test coverage)."""
        return views.run_summaries(eng.store, limit)

    @app.get("/api/runs/{sha}")
    def run_detail(eng: Eng, sha: str) -> dict:
        """One recorded test run with `durations` sorted slowest first and `failing_cases`."""
        d = views.run_detail(eng.store, sha)
        if d is None:
            raise HTTPException(404, f"run {sha} not found")
        return d

    @app.get("/api/flaky")
    def flaky(eng: Eng) -> list[dict]:
        """Flaky tests (passed and failed on the same commit), grouped by test and sorted by total failures."""
        grouped: dict[str, dict] = {}
        for row in eng.store.flaky_tests():
            t = row["test"]
            if t not in grouped:
                grouped[t] = {"test": t, "passes": 0, "failures": 0, "commits": 0, "last_sha": row["sha"]}
            grouped[t]["passes"] += row["passes"]
            grouped[t]["failures"] += row["failures"]
            grouped[t]["commits"] += 1
            grouped[t]["last_sha"] = row["sha"]
        res = list(grouped.values())
        res.sort(key=lambda x: x["failures"], reverse=True)
        return res

    @app.get("/api/kg")
    def knowledge_graph(request: Request, eng: Eng, symbols: bool = Query(True)) -> dict:
        """Code knowledge graph: repositories, files, symbols and tests, with typed evidence edges."""
        sha = eng.store.latest_run_sha()
        if not sha:
            raise HTTPException(404, "no recorded run yet; run `codetwin record` first")

        key = (sha, eng.store.latest_run_recorded())
        cache = getattr(request.app.state, "_kg_cache", None)
        if cache is None or cache[0] != key:
            try:
                from ..kg import from_engine
                from ..kg.export import to_json
                kg = from_engine(eng, sha)
                raw = to_json(kg)
            except RuntimeError as e:
                raise HTTPException(404, str(e)) from e
            nodes = raw.get("nodes", [])
            edges = raw.get("links", raw.get("edges", []))
            stats = raw.get("stats", kg.stats())
            cache = (key, {"nodes": nodes, "edges": edges, "stats": stats})
            request.app.state._kg_cache = cache

        base_data = cache[1]
        if not symbols:
            nodes = [n for n in base_data["nodes"] if n.get("kind") != "symbol"]
            node_ids = {n["id"] for n in nodes}
            edges = [e for e in base_data["edges"] if e.get("source") in node_ids and e.get("target") in node_ids]
            nk = Counter(n["kind"] for n in nodes if "kind" in n)
            ek = Counter(e["kind"] for e in edges if "kind" in e)
            stats = {
                "nodes": len(nodes),
                "edges": len(edges),
                "node_kinds": dict(sorted(nk.items())),
                "edge_kinds": dict(sorted(ek.items())),
            }
            return {"nodes": nodes, "edges": edges, "stats": stats}
        return {"nodes": base_data["nodes"], "edges": base_data["edges"], "stats": base_data["stats"]}

    @app.get("/api/calibration")
    def calibration(eng: Eng) -> dict:
        """Observed miss rate of labelled decisions over time, against the target alpha."""
        return views.calibration(eng.store)

    @app.get("/api/savings")
    def savings_report(eng: Eng) -> dict:
        """Test time saved by selection across stored decisions, and abstention/miss counts."""
        return savings(eng.store)

    @app.get("/api/map")
    def system_map(eng: Eng) -> dict:
        """Whole-project graph: files and tests, edges typed by evidence."""
        ch = eng.change(require_run=False)
        run = ch.prev
        base = ch.base if run is not None else None
        g = build_graph(ch.facts_now, run)
        tests = set(ch.tests_now) | (set(run.durations) if run else set())
        nodes = [{"id": n, "label": "unresolved" if n == "?" else label(n), "kind": "unknown" if n == "?" else
                  "test" if n in tests else "source", "path": n} for n in g.nodes]
        seen, edges = set(), []
        for u, v, data in g.edges(data=True):
            key = (u, v, data["type"])
            if key not in seen:
                seen.add(key)
                edge = {"source": u, "target": v, "type": data["type"]}
                if data.get("detail"):          # e.g. the dynamic calls behind an unresolved link
                    edge["detail"] = data["detail"]
                edges.append(edge)
        return {"nodes": nodes, "edges": edges, "recorded_commit": base}

    @app.get("/api/graph")
    def graph(eng: Eng, file: str, lines: str | None = None) -> dict:
        try:
            return build_view(eng, file, parse_lines(lines))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/heatmap")
    def heatmap(eng: Eng) -> dict:
        """Per source file: size, functions, how many of them a recorded test runs, tests and importers.
        Drives the code health map (a treemap sized by lines, coloured by the share of functions tests run)."""
        base = eng.store.latest_run_sha()
        return {"files": _source_files(eng), "recorded_commit": base, "has_coverage": base is not None}

    @app.get("/api/hotspots")
    def hotspots(eng: Eng) -> dict:
        """Source files by how often git history changed them and how much of them tests run: a file that changes
        often and is mostly untested is where a missed test is most likely (CodeScene-style hotspots)."""
        from ..review.analyzers.forgotten_change import HISTORY, MAX_COMMIT_FILES, history
        commits = history(eng.root)       # newest non-merge commits, bulk commits left out (as review CT008 reads it)
        churn = Counter(p for c in commits for p in c)
        files = [{**f, "changes": churn.get(f["path"], 0)} for f in _source_files(eng)]
        return {"files": files, "commits": len(commits), "history_limit": HISTORY, "bulk_limit": MAX_COMMIT_FILES,
                "coupled": _coupled({f["path"] for f in files}, commits), "recorded_commit": eng.store.latest_run_sha()}

    @app.get("/api/replay")
    def history_replay(eng: Eng) -> dict:
        """What really ran for every labelled change, and the same history replayed under other risk targets."""
        changes = eng.store.labelled_changes()
        durations = {sha: eng.store.durations(sha) for sha in {c["base"] for c in changes}}
        return {"alpha": eng.cfg.alpha, "actual": replay.actual(changes, durations),
                "curve": [replay.replay(changes, a, durations) for a in replay.ALPHAS]}

    @app.get("/api/file")
    def file_detail(eng: Eng, path: str) -> dict:
        """One file for the explorer: its text, its functions with the tests that run each, what it uses and what
        uses it (typed by evidence). Only files CodeTwin analysed are served, never an arbitrary path."""
        facts = eng.facts_now()
        base = eng.store.latest_run_sha()
        run = eng.store.get_run(base) if base else None
        tests = set(eng.tests_now()) | (set(run.durations) if run else set())
        # The file is looked up in CodeTwin's own list of analysed files; the request's text never becomes a path.
        known = {k: k for k in (*facts, *tests)}
        rel = known.get(path)
        if rel is None:
            raise HTTPException(404, f"{path} is not a file CodeTwin analysed")
        root = Path(eng.root).resolve()
        p = (root / rel).resolve()
        if not p.is_relative_to(root) or not p.is_file():
            raise HTTPException(404, f"{path} not found")
        size = p.stat().st_size
        text = p.read_text(encoding="utf-8", errors="replace") if size <= 400_000 else None
        g = build_graph(facts, run)

        def links(edges, far: int) -> list[dict]:
            seen: dict[tuple[str, str], dict] = {}
            for e in edges:
                other, data = e[far], e[2]
                key = (other, data["type"])
                if key not in seen:
                    seen[key] = {"path": other, "type": data["type"], **({"detail": data["detail"]} if data.get("detail") else {})}
            return sorted(seen.values(), key=lambda x: (x["path"], x["type"]))

        covered = run.covered if run else {}
        ff = facts.get(path)
        cur = ff.symbols if ff else []
        base_ff = eng.store.get_static(base).get(path) if base else None
        symbols = [{"name": name, "kind": kind, "start": start, "end": end, "new": ts is None,
                    "tests": sorted(ts or [])}
                   for (name, kind, start, end), ts in zip(cur, _symbol_tests(cur, base_ff.symbols if base_ff else [],
                                                                               covered, path), strict=True)]
        return {"path": path, "kind": "test" if path in tests else "source", "size": size,
                "lines": text.splitlines() if text is not None else None, "symbols": symbols,
                "uses": links(g.out_edges(path, data=True), 1) if path in g else [],
                "used_by": links(g.in_edges(path, data=True), 0) if path in g else [],
                "runs": sorted(covered.get(path, {})) if path in covered else [],
                "recorded_commit": base, "has_coverage": run is not None}

    @app.get("/api/crossrepo")
    def crossrepo(eng: Eng, base: str = Query("HEAD")) -> dict:
        """Cross-repository impact of the changes since `base` (default: uncommitted changes against HEAD):
        which files in connected repositories use what changed, which of their tests to run, and what is unknown.
        Read-only: unlike `codetwin crossrepo`, the analysis is not stored."""
        base = _ref(base) or "HEAD"
        from ..crossrepo.analysis import for_change
        try:
            diff = eng.changed(base)
        except RuntimeError as e:  # unknown ref, not a git repository (git helper raises RuntimeError)
            raise HTTPException(400, f"cannot diff against {base!r}: {e}") from e
        out = for_change(eng.cfg, eng.facts_now(), diff, eng.is_source)
        out["base"] = base
        out["changed_files"] = sorted(f for f in diff if eng.is_source(f))
        return out

    @app.post("/api/review")
    def review(eng: Eng, req: ReviewRequest) -> dict:
        """Review the current change like `codetwin review --format json` (selects first, so a decision is stored)."""
        from ..commands.review import review_change
        try:
            rev, ctx = review_change(eng, _ref(req.base) or None, use_llm=req.llm)
        except (RuntimeError, SystemExit) as e:
            raise HTTPException(400, str(e)) from e
        out = rev.to_dict()
        out["changed"] = {f: len(lines) for f, lines in ctx.changed.items()}
        out["reasons"] = ctx.decision.get("reasons", [])
        return out

    @app.get("/api/change")
    def my_change(eng: Eng) -> dict:
        """The working tree's change against the recorded commit (what `codetwin select` would judge)."""
        from . import workflow
        try:
            return workflow.current_change(eng)
        except RuntimeError as e:
            raise HTTPException(404, str(e)) from e

    @app.post("/api/select")
    def select(eng: Eng) -> dict:
        """Like `codetwin select`: decide which tests the current change needs (the decision is stored)."""
        from . import workflow
        try:
            return workflow.select_for_change(eng)
        except workflow.Busy as e:
            raise HTTPException(409, str(e)) from e
        except (ValueError, RuntimeError) as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/run")
    def run_selected(eng: Eng, req: RunRequest) -> dict:
        """Like `codetwin run`: run the given test files of this project with its own test runner."""
        from . import workflow
        try:
            return workflow.run_tests(eng, req.tests)
        except workflow.Busy as e:
            raise HTTPException(409, str(e)) from e
        except (ValueError, RuntimeError) as e:       # RuntimeError: no test runner for this project (the message says how)
            raise HTTPException(400, str(e)) from e

    @app.post("/api/sample-change")
    def sample_change(eng: Eng, req: SampleRequest) -> dict:
        """Demo helper on a clean checkout: add one harmless line to a tested function, or take it out again."""
        from . import workflow
        try:
            return workflow.apply_sample(eng) if req.action == "apply" else workflow.undo_sample(eng)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(409, str(e)) from e

    @app.post("/api/weakcheck")
    def weakcheck(eng: Eng, req: WeakRequest) -> dict:
        """Extreme-mutation check of the changed functions, like `codetwin weakcheck --json`."""
        from ..commands.weakcheck import check_weak
        try:
            return check_weak(eng, _ref(req.base) or None, timeout=req.timeout)
        except RuntimeError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/ask")
    def ask(eng: Eng, req: AskRequest) -> dict:
        """Answer a question about what the dashboard shows. Sends the question, the page's evidence (JSON, no
        source code) and a project summary to the configured LLM ([llm] settings); stores nothing."""
        import json as _json

        from ..llm import LLMError, LLMNotConfigured, LLMRateLimited, client_from_config
        summary = {"packages": eng.cfg.packages, "target_miss_rate": eng.cfg.alpha,
                   "labelled_changes": len(eng.store.calibration()), "recorded_commit": eng.store.latest_run_sha()}
        evidence = _json.dumps(req.context, default=str)[:24000] if req.context is not None else "none"
        messages = [{"role": "system", "content": ASK_SYSTEM},
                    {"role": "user", "content": f"Project: {_json.dumps(summary)}\nPage: {req.page or 'unknown'}\n"
                                                f"Evidence on this page (JSON):\n{evidence}"}]
        for h in req.history[-6:]:
            messages.append({"role": h.role, "content": h.content[:4000]})
        messages.append({"role": "user", "content": req.question})
        try:
            r = client_from_config(eng.cfg).chat(messages, max_tokens=700, temperature=0.2, reasoning="low")
        except LLMNotConfigured as e:
            raise HTTPException(503, str(e)) from e
        except LLMRateLimited as e:
            raise HTTPException(429, str(e)) from e
        except LLMError as e:
            raise HTTPException(502, str(e)) from e
        try:
            answer = r["choices"][0]["message"]["content"] or ""
            if not isinstance(answer, str):
                raise TypeError(type(answer).__name__)
        except (KeyError, IndexError, TypeError) as e:
            raise HTTPException(502, f"the LLM provider returned an answer of an unexpected shape ({e!r})") from e
        return {"answer": answer.strip(), "provider": r.get("codetwin_provider"), "model": r.get("codetwin_model")}

    if static_dir and Path(static_dir).is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="dashboard")
    return app
