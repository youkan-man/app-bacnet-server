import argparse
from dataclasses import replace
import uvicorn

from .api import create_app
from .settings import Settings


def main(role: str | None = None) -> None:
    parser = argparse.ArgumentParser(description="BACnet Workbench")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    settings = Settings.from_env(role)
    if args.host:
        settings = replace(settings, host=args.host)
    if args.port:
        if not 1 <= args.port <= 65535:
            parser.error("Port must be 1..65535")
        settings = replace(settings, port=args.port)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port,
                workers=1, proxy_headers=False, server_header=False)


def server() -> None:
    main("server")
