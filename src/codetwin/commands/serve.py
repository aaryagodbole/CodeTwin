"""`codetwin serve`: read-only API (and optionally the built dashboard) on localhost."""
from __future__ import annotations

NAME, HELP, ORDER = "serve", "start the dashboard API on localhost (needs codetwin-ai[server])", 70


def add_arguments(p) -> None:
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                   help="a host name this dashboard is opened under (devbox.local, a proxy); may be repeated")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--static", help="directory of a built dashboard to serve at / (default: the one bundled in "
                                    "release packages, if any)")


def run(args) -> int:
    try:
        import uvicorn

        from ..server.app import create_app
    except ImportError:
        print('codetwin serve needs the server extra: pip install "codetwin-ai[server]"')
        return 2
    from pathlib import Path

    static = args.static or (Path(__file__).resolve().parent.parent / "server" / "static")
    has_ui = Path(static).is_dir()
    where = f"dashboard on http://{args.host}:{args.port}/ and " if has_ui else ""
    print(f"CodeTwin: {where}API on http://{args.host}:{args.port}/api/docs", flush=True)
    allowed = (args.host, *args.allow_host)                            # a name given to --host is one too
    _run(uvicorn, create_app(args.root, static if has_ui else None, allowed_hosts=allowed), args.host, args.port)
    return 0


def _run(uvicorn, app, host: str, port: int) -> None:
    """`uvicorn.run`, except that a stop signal also ends the test runners. uvicorn waits for the request that runs
    them before it shuts down, and they are in their own process groups, so the signal does not reach them."""
    import contextlib

    from .. import proc

    class Server(uvicorn.Server):
        def handle_exit(self, sig, frame) -> None:
            proc.kill_all()
            super().handle_exit(sig, frame)

    with contextlib.suppress(KeyboardInterrupt):
        Server(uvicorn.Config(app, host=host, port=port, log_level="warning")).run()
