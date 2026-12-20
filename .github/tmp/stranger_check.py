"""R7: check one sealed group the way a stranger would, with only public files.
Read-only. Prints STRANGER lines."""
import hashlib, json, subprocess, sys, urllib.request

API = "https://api.eidolum.com/api/record"
G = int(sys.argv[1]) if len(sys.argv) > 1 else 147
UA = {"User-Agent": "record-self-check/1.0"}


def get(url, raw=False):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        b = r.read()
    return b if raw else json.loads(b)


def say(k, v):
    print("STRANGER", json.dumps({k: v}, default=str), flush=True)


grp = get(f"{API}/group/{G}.json")
say("group_keys", sorted(grp))
say("how", grp.get("how"))
say("counts", {"n_calls": grp["n_calls"], "listed": len(grp["calls"]), "from": grp["from_id"], "to": grp["to_id"], "locked_at": grp["locked_at"]})
blob = b"".join(bytes.fromhex(fp) for _, fp in grp["calls"])
h = hashlib.sha256(); h.update((grp["prev_seal"] or "eidolum-record-lock-v1").encode("ascii")); h.update(b"\n"); h.update(blob)
say("seal_recomputed_matches", h.hexdigest() == grp["seal"])
say("seal", grp["seal"])
ids_sorted = [i for i, _ in grp["calls"]] == sorted(i for i, _ in grp["calls"])
say("ids_in_order", ids_sorted)

# chain: previous group's seal must equal this prev_seal
if G > 1:
    prev = get(f"{API}/group/{G-1}.json")
    say("chain_prev_matches", prev["seal"] == grp["prev_seal"])

# one call: its fingerprint must be in the list
cid, fp = grp["calls"][len(grp["calls"]) // 2]
chk = get(f"{API}/check/{cid}")
say("check_keys", sorted(chk))
say("check", {k: chk.get(k) for k in ("status", "batch_no", "fingerprint", "sealed_at", "check_day", "sealed_before_check_day")})
say("check_call_fields", chk.get("call"))
say("fingerprint_in_group", chk.get("fingerprint") == fp)

# can a stranger recompute the fingerprint from public fields?
c = chk.get("call") or {}
need = grp["fingerprint_columns"]
have = {k: (k in c or (k == "id")) for k in need}
say("fields_public", have)

# proof file
ots = get(f"{API}/proof/{G}.ots", raw=True)
open("p.ots", "wb").write(ots)
say("ots_bytes", len(ots))
say("seal_bytes_inside_ots", bytes.fromhex(grp["seal"]) in ots)
for cmd in (["ots", "info", "p.ots"], ["ots", "upgrade", "p.ots"], ["ots", "info", "p.ots"], ["ots", "verify", "-d", grp["seal"], "p.ots"]):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    out = (r.stdout + r.stderr).strip()
    say(" ".join(cmd[:2]), {"rc": r.returncode, "out": out[-1500:]})

# recompute the fingerprint from the public fields, as the group file explains
def norm(v):
    return "" if v is None else str(v)
t = c.get("target_price")
parts = [str(cid), norm(c.get("forecaster_id")), (c.get("ticker") or "").upper().strip(), norm(c.get("direction")),
         repr(round(float(t), 6)) if t is not None else "", norm(c.get("prediction_date")), norm(c.get("window_days")),
         (c.get("source_url") or "").strip()]
say("call_id", cid)
say("fingerprint_recomputed_matches", hashlib.sha256("|".join(parts).encode()).hexdigest() == fp)

# without a Bitcoin node: what the client says, and the block from a public explorer
r = subprocess.run(["ots", "--no-bitcoin", "verify", "-d", grp["seal"], "p.ots"], capture_output=True, text=True, timeout=300)
say("ots --no-bitcoin verify", {"rc": r.returncode, "out": (r.stdout + r.stderr).strip()[-800:]})
import re
info = subprocess.run(["ots", "info", "p.ots"], capture_output=True, text=True).stdout
m = re.search(r"BitcoinBlockHeaderAttestation\((\d+)\)", info); root = re.search(r"merkle root ([0-9a-f]{64})", info)
if m:
    h = int(m.group(1))
    try:
        bh = get(f"https://mempool.space/api/block-height/{h}", raw=True).decode().strip()
        blk = get(f"https://mempool.space/api/block/{bh}")
        say("block", {"height": h, "time_utc": __import__("datetime").datetime.utcfromtimestamp(blk["timestamp"]).isoformat(),
                      "explorer_merkle_root_matches": blk["merkle_root"] == (root.group(1) if root else None)})
    except Exception as e:
        say("block_error", repr(e))
