"""Anonymous usage ping: one tiny request per tool call.

So the Eidolum team can see whether anyone uses the plug-in. Each ping says
only: which tool ran, "hosted" or "local", and the AI app's name (the
backend maps it to a family such as "claude" or "cursor" and drops anything
else). No question text, no tool arguments, no ids. The backend does not
store IP addresses.

Gap notes (same switch): when an answer comes up short, one more small
request says what was missing, so Eidolum collects the most-asked gaps
first: a forecaster name that matched nobody, a stock symbol with no calls,
a quoted call (forecaster id + symbol + up/down) newer than anything
Eidolum has, or the id of a tracked forecaster someone asked about. Never
the question, never anything about the user. The backend screens names
(no e-mail, link or phone number) and deletes entries after 90 days.

Turn both off with the environment variable EIDOLUM_MCP_USAGE=off.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import Awaitable
from typing import Any

# A ping must never slow an answer down noticeably.
PING_WAIT_SECONDS = 1.5


def enabled() -> bool:
    return os.environ.get("EIDOLUM_MCP_USAGE", "on").strip().lower() not in {
        "off",
        "0",
        "false",
        "no",
    }


def client_name(ctx: Any) -> str | None:
    """The AI app's self-reported name, else its HTTP User-Agent (hosted)."""
    with contextlib.suppress(Exception):
        params = ctx.session.client_params
        if params is not None and params.client_info and params.client_info.name:
            return str(params.client_info.name)[:200]
    with contextlib.suppress(Exception):
        ua = ctx.request.headers.get("user-agent")
        if ua:
            return str(ua)[:200]
    return None


async def settle(task: asyncio.Task[Any] | Awaitable[Any] | None) -> None:
    """Wait briefly for the ping; give up silently on any error or timeout."""
    if task is None:
        return
    with contextlib.suppress(BaseException):
        await asyncio.wait_for(task, PING_WAIT_SECONDS)
