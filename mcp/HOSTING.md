# Hosting the connector at mcp.eidolum.com (Railway)

People add one address to Claude, ChatGPT or Cursor: **https://mcp.eidolum.com/mcp**.
This file is how that address is set up, as single steps you can do from a phone.
The code needs nothing more: `python app.py` serves the app on Railway's `$PORT`, and
`/healthz` shows the version.

Until 2026-12-20 the connector ran on Vercel at `eidolum-mcp.vercel.app`. That team was
paused for going over the free plan's requests, and a `vercel.app` address does not match
the service's own domain, which the Anthropic directory review asks for.

## What it costs

- **Measured** (tool-run, 2026-12-20, local run of `uvicorn eidolum_mcp.http_app:app` on 0.24.16):
  77 MB of memory at rest, 78 MB after 31 tool-list calls.
- **Estimated** (read-from-code): under load the read cache can hold up to 512 API answers
  for 5 minutes, so memory should stay under about 250 MB.
- **Railway's prices** (docs.railway.com/pricing, read 2026-12-20): $10 per GB of memory a
  month and $20 per vCPU a month, billed by the minute.
  - Memory at rest: 0.08 GB, about **$0.80 a month**.
  - With light CPU (0.01 to 0.05 vCPU on average) and busy peaks, about **$1 to $3 a month**.
  - The Pro plan's included $20 is already used by the API, worker and database, so this is
    added to the bill.
- **To check after a week:** open the service, then **Metrics**, and read memory and CPU.

## Steps (you do these; about 15 minutes, nothing here can break the API)

Open **railway.com** in the phone browser and sign in. Then:

1. Open the Eidolum project, the one with the services `eidolum`, `hopeful-expression` and
   Postgres.
2. Tap **+ Create** (or **+ New**), then **GitHub Repo**, then **nimrodryder/eidolum**.
   A new service appears and starts building. Its first build may fail; that is fine
   until step 4 is done.
3. Tap the new service, then **Settings**. Under **Service name**, type `mcp`.
4. Still in **Settings**, under **Source**, set **Root Directory** to `/mcp`.
5. Under **Source**, set **Watch Paths** to `/mcp/**`. Other folders then do not rebuild
   this service.
6. Under **Deploy**, set **Healthcheck Path** to `/healthz`. Leave **Start Command**
   empty: the `Procfile` in `mcp/` says `python app.py`.
7. Tap **Variables**, then **+ New Variable**. For the name, type `EIDOLUM_SITE_KEY`. For the
   value, type `${{eidolum.SITE_SERVER_KEY}}`, then tap **Add**. This points at the key the
   API already holds, so no secret is copied, and the API stops counting every connector
   user as one address.
   - If Railway says the API has no `SITE_SERVER_KEY`, skip this step and tell me. The
     connector still works, but at busy times users share one rate limit.
8. Tap **Deploy** (or **Apply changes**), then wait for the green **Active** mark.
9. Tap **Settings**, then **Networking**, then **Generate Domain**. If it asks for a port,
   pick the one shown, which is Railway's `$PORT`.
10. Open the new address with `/healthz` at the end, for example
    `https://mcp-production-xxxx.up.railway.app/healthz`. It should show
    `{"ok":true,"version":"…", ...}` with the version number. Send me the address; I run the full check
    through it (workflow "MCP hosted check").
11. Back in **Settings**, then **Networking**, tap **+ Custom Domain** and type
    `mcp.eidolum.com`. Railway shows two records: a CNAME and a TXT. Keep that screen open.
12. In a new tab, open the place where `api.eidolum.com`'s record is kept (most likely
    **Namecheap**: **Domain List**, then **eidolum.com**, then **Manage**, then
    **Advanced DNS**).
13. Tap **Add New Record**, then **CNAME Record**. For **Host**, type `mcp`. For **Value**,
    paste the CNAME value Railway shows. Leave **TTL** on **Automatic**, then tap the
    green check.
14. Tap **Add New Record**, then **TXT Record**. Use exactly the **Host** and **Value**
    Railway shows for the TXT record, then tap the green check.
15. Back in Railway, wait for a green check next to `mcp.eidolum.com`. It usually takes
    minutes; DNS can take longer, and the certificate comes within an hour after that.
16. Open **https://mcp.eidolum.com/healthz**. When it shows the version, tell me
    "mcp.eidolum.com עובד".

After step 16 (the "flip" pull request, which needs your OK to merge):

- Every page, `server.json`, the README and the skill text move to the new address.
- The old Vercel address forwards `/mcp` to the new one, once Vercel is back.
- **You** change the connection address of the Anthropic directory submission at
  claude.ai/directory/manage (your Eidolum entry, field **Connection**).
- **You** publish the new version to the MCP registry, with the GitHub workflow
  **Publish plug-in to the MCP Registry**. It runs only on your OK.

## Variables the service reads (all optional)

| name | default | what it does |
|---|---|---|
| `EIDOLUM_SITE_KEY` | empty | The API's `SITE_SERVER_KEY`. Sent with every API read so the API spreads this service over its site buckets. Never set it on your own computer. |
| `EIDOLUM_MCP_RATE_PER_MINUTE` | 300 | Requests one address may send to `/mcp` per minute; `0` = off. An abuse stop only: one AI app's users share that app's addresses. |
| `EIDOLUM_MCP_RATE_CEILING` | 3000 | Requests the whole service takes per minute; `0` = no ceiling. |
| `EIDOLUM_MCP_IP_HEADER` | `x-real-ip` | Header the caller's address is read from. Railway sets `X-Real-IP`. |
| `EIDOLUM_MCP_PUBLIC_URL` | `https://mcp.eidolum.com/mcp` | The address shown as "the" connector address. |
| `EIDOLUM_API_BASE` | `https://api.eidolum.com` | Where API reads go. Keep the public address: the API listens on `0.0.0.0`, which Railway's private network may not reach. |
| `EIDOLUM_MCP_USAGE` | on | `off` stops the anonymous usage ping. |
| `HOST` | `0.0.0.0` | `::` to also listen on Railway's private network. |

## Option 2, with no DNS step: `api.eidolum.com/mcp`

The API (FastAPI, root `backend/`) could forward `POST /mcp` to this service.

- **Size:** about 30 lines with httpx. The connector is stateless and answers plain JSON, so
  nothing streams.
- **Not built, because:**
  - every connector request would pass through the API's own process and its per-address
    limits;
  - it still needs this service to exist (steps 1 to 10);
  - the public network adds a hop, and the private network may not reach the service (see
    `EIDOLUM_API_BASE`).
- **When it makes sense:** if adding the DNS record is a problem, say so and I will build
  it as its own pull request.

## Check after any change

- **On demand:** run the GitHub workflow **MCP hosted check** with the address ending in
  `/mcp-test` and questions "all". `/mcp-test` gives the same answers as `/mcp`, but its
  usage pings count as Eidolum's tests, not people's.
- **Weekly:** **MCP live check** keeps running the plug-in inside GitHub against the API.
