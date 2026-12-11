"""Vercel entrypoint for the hosted connector.

The app itself lives in src/eidolum_mcp/http_app.py; this file only makes the
src/ layout importable without installing the package.
"""

import pathlib
import sys

_SRC = pathlib.Path(__file__).resolve().parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from eidolum_mcp.http_app import app  # noqa: F401
