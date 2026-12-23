"""Command line: python -m chat_ui"""
import argparse
import os
import secrets

import uvicorn
from pydantic import ValidationError

from task_d_api.app import build_app
from task_d_api.config import ApiSettings

from .server import add_chat


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m chat_ui", description="Chat in the browser (local demo).")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        ApiSettings()
    except ValidationError:
        # No secret configured: use a random one that lasts until the server stops.
        os.environ["API_TOKEN_SECRET"] = secrets.token_hex(32)
    app = add_chat(build_app(trace=True), ApiSettings())
    print(f"Open http://localhost:{args.port}   (Ctrl+C to stop)")
    # This machine only: the demo login has no password.
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
