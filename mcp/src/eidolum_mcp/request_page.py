"""'Ask Eidolum to add it': a small page on the plug-in's own host (Part I3).

Given, not taken. A miss answer (a name Eidolum does not track, a video it
has not checked) carries a link to this page with what to add after '#'. A
browser never sends that part of a link to any server, so opening the page
sends nothing. The page shows it in one field the person can change, and
sends it only when they press the button, in the request body (never in
the web address: the host's request log keeps address lines for 90 days).

What is kept is what the lists already keep (backend services):
  name   the requested-names list: screened (no e-mail, link or phone
         number, at most 6 words and 60 characters), with the first and
         last day asked and how many asked; deleted after 90 days.
  video  the requested-videos list: the video's public id.
Nothing about the person: no account, no e-mail field, nothing stored in the
browser. Its own rate limit (5 a minute per network address).
"""

from __future__ import annotations

import html
import re
from typing import Any

from . import __version__, candidates, hosting, shape
from .client import EidolumClient
from .try_page import FAVICON, _logo_svg

KINDS = ("name", "video")
NAME_MAX = 60
NAME_WORDS = 6
VIDEO_MAX = 500
DEFAULT_REQUEST_RATE = 5
DEFAULT_REQUEST_CEILING = 60

_EMAIL = re.compile(r"\S+@\S+\.\S+")
_LINK = re.compile(r"(https?://|www\.|\.com\b|\.io\b|\.net\b|\.org\b)", re.I)
_PHONE = re.compile(r"\d[\d\s\-().]{6,}\d")
_NAME_OK = re.compile(r"^[\w .&'\-@]+$", re.UNICODE)

SENT_NAME = (
    "Sent. Thank you. Eidolum counts how often each name is asked for, to decide what to "
    "add; nothing is promised and there is no date for it."
)
SENT_VIDEO = "Sent. The video is on Eidolum's list of requested videos. It is not checked right away."
ALREADY_VIDEO = "Eidolum has already checked this video. Ask Claude about it, or paste the link there."
BAD_NAME = (
    "Type the name of a channel or account only (up to 6 words), without links, "
    "e-mail addresses or phone numbers."
)
BAD_VIDEO = "That is not a YouTube video link. Paste a link such as https://youtu.be/... or the video id."
TOO_MANY = "Too many requests from your address. Try again in {s} seconds."
FAILED = "Eidolum could not take the request just now. Try again in a minute."


class RequestInputError(ValueError):
    pass


def request_limit() -> hosting.RateLimit:
    """Its own abuse stop: 5 sends a minute per address, 60 for the host."""
    return hosting.RateLimit(
        per_minute=hosting._int_env("EIDOLUM_REQUEST_RATE_PER_MINUTE", DEFAULT_REQUEST_RATE),
        ceiling=hosting._int_env("EIDOLUM_REQUEST_RATE_CEILING", DEFAULT_REQUEST_CEILING),
    )


async def forward(client: EidolumClient, kind: str, value: str) -> str:
    """Send one request on to Eidolum's lists; the message for the person.
    Raises EidolumAPIError when Eidolum cannot be reached."""
    if kind == "video":
        body = await client.get("/api/simple/video-check", {"url": value})
        status = body.get("status") if isinstance(body, dict) else None
        if status == "found":
            return ALREADY_VIDEO
        if status == "bad_link":
            raise RequestInputError(BAD_VIDEO)
        return SENT_VIDEO
    # via="request": the backend keeps a name ONLY with this marker, so names
    # that older plug-in versions still send from conversations are dropped.
    await client.report_gap({"kind": "name", "value": value, "via": "request"})
    return SENT_NAME


def clean(kind: Any, value: Any) -> tuple[str, str]:
    """(kind, value to send) or RequestInputError with the text to show."""
    if kind not in KINDS or not isinstance(value, str):
        raise RequestInputError(BAD_NAME if kind != "video" else BAD_VIDEO)
    text = " ".join(value.split())
    if kind == "video":
        vid = shape.youtube_video_id(text[:VIDEO_MAX])
        if vid is None:
            raise RequestInputError(BAD_VIDEO)
        return "video", vid
    if (
        not text
        or len(text) > NAME_MAX
        or len(text.split()) > NAME_WORDS
        or _EMAIL.search(text)
        or _LINK.search(text)
        or _PHONE.search(text)
        or not _NAME_OK.match(text)
        or len(candidates.normalise(text)) < 2
    ):
        raise RequestInputError(BAD_NAME)
    return "name", text


def page_html() -> str:
    """The page. It reads what to add from after '#' in the browser; the
    server never sees it until the person presses Send."""
    e = html.escape
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ask Eidolum to add a channel or video</title>
<meta name="robots" content="noindex">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="{FAVICON}">
<link rel="stylesheet" href="/try-fonts.css">
<link rel="stylesheet" href="/try.css">
</head>
<body>
<header class="top">{_logo_svg()}</header>
<main>
<h1>Ask Eidolum to add it</h1>
<p class="sub">Tell Eidolum which finance channel, account or video to check next. The most-asked are added first; there is no date for it.</p>
<form id="req" action="/request" method="post" novalidate>
<fieldset class="kind"><legend>What is it?</legend>
<label class="opt"><input type="radio" name="kind" value="name" checked> A YouTube channel or X account</label>
<label class="opt"><input type="radio" name="kind" value="video"> A YouTube video</label>
</fieldset>
<label for="value" id="value-label">Its name</label>
<div class="field"><input id="value" name="value" class="plain" type="text" autocomplete="off" autocorrect="off" spellcheck="false" maxlength="{VIDEO_MAX}" aria-describedby="msg kept"><button id="send" type="submit" class="btn">Send</button></div>
<p id="msg" class="msg" role="status" aria-live="polite"></p>
</form>
<p id="kept" class="muted small">What is kept: what you send, the day, and how many people asked for it, for 90 days. Nothing about you: no account, no e-mail, nothing stored in your browser. Nothing is sent until you press Send.</p>
</main>
<footer>
<p class="links"><a href="/">The plug-in</a><a href="/privacy">Privacy</a><span>Version {e(__version__)}</span></p>
</footer>
<script type="application/json" id="cands">{candidates_json()}</script>
<script src="/request.js" defer></script>
</body></html>"""


def result_html(message: str) -> str:
    """The answer for a browser without script (a plain form post)."""
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<meta name=\"robots\" content=\"noindex\"><title>Eidolum</title>"
        "<link rel=\"stylesheet\" href=\"/try.css\"></head><body><main>"
        f"<h1>Ask Eidolum to add it</h1><p>{html.escape(message)}</p>"
        "<p><a href=\"/request\">Back</a></p></main></body></html>"
    )


REQUEST_JS = r"""
(function () {
  "use strict";
  var form = document.getElementById("req");
  var input = document.getElementById("value");
  var label = document.getElementById("value-label");
  var msg = document.getElementById("msg");
  var send = document.getElementById("send");
  var radios = [].slice.call(document.querySelectorAll('input[name="kind"]'));
  function kind() { var k = "name"; radios.forEach(function (r) { if (r.checked) k = r.value; }); return k; }
  function setKind(k) {
    radios.forEach(function (r) { r.checked = r.value === k; });
    label.textContent = k === "video" ? "The video's link" : "Its name";
    input.setAttribute("inputmode", k === "video" ? "url" : "text");
  }
  radios.forEach(function (r) { r.addEventListener("change", function () { setKind(kind()); msg.textContent = ""; }); });

  // What to add comes after "#" in the link (never sent to a server).
  var CANDIDATES = JSON.parse(document.getElementById("cands").textContent || "{}");
  var h = location.hash.replace(/^#/, "");
  var m = /^(name|video|c)=(.*)$/.exec(h);
  if (m) {
    var v = "";
    try { v = decodeURIComponent(m[2]); } catch (x) { v = ""; }
    if (m[1] === "c") { v = CANDIDATES[v] || ""; setKind("name"); }
    else setKind(m[1]);
    input.value = v.slice(0, 500);
  } else setKind("name");

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var value = input.value.trim();
    if (!value) { msg.textContent = kind() === "video" ? "Paste the video's link." : "Type the name."; input.focus(); return; }
    send.disabled = true;
    msg.textContent = "Sending\u2026";
    fetch("/request", { method: "POST", headers: { accept: "application/json", "content-type": "application/json" },
      body: JSON.stringify({ kind: kind(), value: value }) }).then(function (r) {
      return r.json().catch(function () { return {}; });
    }).then(function (b) {
      msg.textContent = (b && (b.message || b.error)) || "Eidolum could not take the request just now. Try again in a minute.";
    }).catch(function () {
      msg.textContent = "Eidolum could not take the request just now. Try again in a minute.";
    }).then(function () { send.disabled = false; });
  });
})();
"""


def candidates_json() -> str:
    """Our candidate ids and display names, for links that carry only the id."""
    import json

    data = {c.id: c.name for c in candidates.CANDIDATES}
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
