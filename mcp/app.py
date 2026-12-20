"""Entry point for the hosted connector.

Railway (see HOSTING.md) starts it with `python app.py`, which serves the app
on $PORT. Vercel imports `app` from here (pyproject [tool.vercel]). The app
itself lives in src/eidolum_mcp/http_app.py; this file only makes the src/
layout importable without installing the package.
"""

import os
import pathlib
import sys

_SRC = pathlib.Path(__file__).resolve().parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from eidolum_mcp.http_app import app

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        # HOST=:: also listens on Railway's private (IPv6) network.
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        log_level="warning",
        # The real caller's address comes from the host's X-Real-IP header
        # (hosting.caller_address), not from uvicorn's proxy handling.
        proxy_headers=False,
        timeout_graceful_shutdown=20,
    )
