"""Entry point for the self-contained Windows distributions (no installer)."""
from __future__ import annotations

import argparse
from dataclasses import replace
import logging
from logging.handlers import RotatingFileHandler
import multiprocessing
import os
from pathlib import Path
import sys
import threading
import webbrowser


def state_directory(role: str, explicit: str | None = None) -> Path:
    if role not in {"server", "client"}:
        raise ValueError("role must be server or client")
    selected = explicit or os.environ.get("WORKBENCH_STATE_DIR")
    if selected:
        return Path(selected).expanduser().resolve()
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    return base / "BACnetWorkbench" / role


def browser_url(host: str, port: int) -> str:
    host = "127.0.0.1" if host in {"0.0.0.0", "::", "[::]"} else host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}/"


def main(role: str) -> None:
    multiprocessing.freeze_support()
    # Redirected Windows streams otherwise use the ANSI code page and fail on Japanese paths.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    from workbench import __version__
    from workbench.api import create_app
    from workbench.settings import Settings
    import uvicorn

    parser = argparse.ArgumentParser(description=f"BACnet Workbench {role.title()} for Windows")
    parser.add_argument("--host", help="HTTP bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, help="HTTP port (server: 8080, client: 8081)")
    parser.add_argument("--state-dir", help="Persistent configuration/database directory")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser at startup")
    parser.add_argument("--version", action="version", version=f"BACnet {role.title()} {__version__}")
    args = parser.parse_args()
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port must be 1..65535")

    try:
        settings = Settings.from_env(role)
        settings = replace(settings,
            host=args.host or os.environ.get("WORKBENCH_HOST") or "127.0.0.1",
            port=args.port if args.port is not None else settings.port,
            state_dir=state_directory(role, args.state_dir))
        settings.state_dir.mkdir(parents=True, exist_ok=True)
        log_dir = settings.state_dir / "logs"
        log_dir.mkdir(exist_ok=True)
        file_log = RotatingFileHandler(log_dir / "workbench.log", maxBytes=5_000_000,
                                      backupCount=3, encoding="utf-8")
        file_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.getLogger().addHandler(file_log)
        logging.getLogger().setLevel(logging.INFO)
        config = uvicorn.Config(create_app(settings), host=settings.host, port=settings.port,
            workers=1, loop="asyncio", http="h11", ws="websockets", lifespan="on",
            proxy_headers=False, server_header=False)
        logging.getLogger("uvicorn").addHandler(file_log)
        server = uvicorn.Server(config)
        url = browser_url(settings.host, settings.port)
        print(f"\nBACnet {role.title()} {__version__}\nOpen: {url}\nData: {settings.state_dir}\n"
              "Stop: Ctrl+C in this window. Closing the browser does not stop BACnet.\n", flush=True)
        done = threading.Event()

        def open_when_started() -> None:
            while not done.wait(0.2):
                if server.started:
                    try:
                        if not webbrowser.open(url):
                            logging.warning("Could not open the default browser; open %s manually", url)
                    except Exception:
                        logging.exception("Could not open the browser; open %s manually", url)
                    return

        if not args.no_browser:
            threading.Thread(target=open_when_started, daemon=True, name="open-browser").start()
        try:
            server.run()
        finally:
            done.set()
            file_log.flush()
        if not server.started:
            raise RuntimeError("The application did not start; see the error above and logs/workbench.log")
    except KeyboardInterrupt:
        return
    except Exception as exc:
        logging.exception("Startup failed")
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        if sys.stdin and sys.stdin.isatty() and not args.no_browser:
            input("Press Enter to close...")
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main(os.environ.get("BACNET_ROLE", "server"))
