"""python -m cadview [--port 8765] - start the preview server on 127.0.0.1."""
import argparse
import socket
import sys

import uvicorn

from .api import HOST, PORT, viewer_url
from .server import create_app


def main():
    ap = argparse.ArgumentParser(prog="python -m cadview", description=__doc__)
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--log-level", default="warning")
    args = ap.parse_args()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex((HOST, args.port)) == 0:
            sys.exit(f"cadview: port {args.port} is already in use (viewer already running?) -> "
                     f"{viewer_url(port=args.port)}")
    print(f"cadview: {viewer_url(port=args.port)}", flush=True)
    uvicorn.run(create_app(), host=HOST, port=args.port, log_level=args.log_level, timeout_graceful_shutdown=1)


if __name__ == "__main__":
    main()
