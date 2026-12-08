"""Minimal OpenTimestamps client: stamp a 32-byte digest on public calendars.

OpenTimestamps (opentimestamps.org) is free and needs no account. A calendar
server takes a SHA-256 digest and returns a receipt; within hours the
calendar commits it into a Bitcoin transaction. Anyone can then verify, with
the receipt, that the digest existed at that time, without trusting us.

Only the two calls we need are implemented (no extra dependency):
  submit(digest)          -> {calendar_url: receipt bytes}
  ots_file(digest, rcpt)  -> a standard .ots proof file for that digest
Verify with the official client:  ots verify -d <digest hex> proof.ots
(`ots upgrade proof.ots` first pulls the Bitcoin part from the calendar).
"""
from __future__ import annotations

import urllib.request

CALENDARS = (
    "https://a.pool.opentimestamps.org",
    "https://b.pool.opentimestamps.org",
)
# Detached-timestamp file header (python-opentimestamps DetachedTimestampFile).
HEADER_MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
MAJOR_VERSION = 1
OP_SHA256 = b"\x08"
_MAX_RECEIPT = 10_000


def submit(digest: bytes, calendars=CALENDARS, timeout: float = 15.0) -> dict:
    """POST the digest to each calendar. Returns the receipts that worked."""
    if len(digest) != 32:
        raise ValueError("digest must be 32 bytes (SHA-256)")
    out = {}
    for cal in calendars:
        req = urllib.request.Request(
            f"{cal}/digest", data=digest, method="POST",
            headers={"Accept": "application/vnd.opentimestamps.v1",
                     "User-Agent": "eidolum-record-lock"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read(_MAX_RECEIPT + 1)
            if r.status == 200 and 0 < len(body) <= _MAX_RECEIPT:
                out[cal] = body
        except Exception as e:
            print(f"[opentimestamps] {cal} failed: {e}", flush=True)
    return out


def ots_file(digest: bytes, receipt: bytes) -> bytes:
    """A .ots file: header, version, SHA-256 file-hash op, digest, receipt."""
    return HEADER_MAGIC + bytes([MAJOR_VERSION]) + OP_SHA256 + digest + receipt
