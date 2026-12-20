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
7. Tap **Variables**, then **+ New Variable**. For the name, type `EIDOLUM_SITE_KEY`. In
   the value box, type `${{` and **pick `eidolum.SITE_SERVER_KEY` from the list Railway
   suggests** (don't type it out: a wrong name may quietly come out empty). Tap **Add**. No
   secret is copied, and the API stops counting every connector user as one address.
   - If the list has no `SITE_SERVER_KEY` under `eidolum`, skip this step and tell me. The
     connector still works, but at busy times its users share one rate limit.
8. Tap **Deploy** (or **Apply changes**), then wait for the green **Active** mark.
9. Tap **Settings**, then **Networking**, then **Generate Domain**. If it asks for a port,
   pick the one shown, which is Railway's `$PORT`.
10. Open the new address with `/healthz` at the end, for example
    `https://mcp-production-xxxx.up.railway.app/healthz`. It should show
    `"ok":true`, the version, and `"site_key":true` (`false` means step 7 did not take).
    Send me the address. I run the full check through it (workflow "MCP hosted check"),
    including whether Railway replaces an address a caller sends itself.
11. Back in **Settings**, then **Networking**, tap **+ Custom Domain** and type
    `mcp.eidolum.com`. Railway shows two records: a CNAME and a TXT. Keep that screen open.
12. In a new tab, open **dash.cloudflare.com** (eidolum.com's DNS is on Cloudflare: its
    nameservers are yolanda and zeus .ns.cloudflare.com). Tap **eidolum.com**, then
    **DNS**, then **Records**.
13. Tap **Add record**. Type: **CNAME**. Name: `mcp`. Target: paste the CNAME value
    Railway shows. **Proxy status: DNS only (grey cloud)**: tap the orange cloud until it
    turns grey. With the orange cloud, Railway would see Cloudflare's addresses as every
    caller, and its certificate can stall. Tap **Save**.
14. Tap **Add record** again. Type: **TXT**. Name and Content: exactly what Railway shows
    for the TXT record. Tap **Save**.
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

## How many requests one question costs (tool-run, local, 2026-12-20)

- **On the connector:** one POST to `/mcp` for each tool call. An AI app also sends one to
  three at the start of a conversation (connect, tool list, card page). Measured with the
  SDK's own client: 1 POST to connect, then 1.2 per tool call over 5 calls, and 1 for the
  tool list.
- **What that means for the limit:** the 300-a-minute limit per address is about 250 tool
  calls a minute from one address. That is high on purpose: all Claude users reach the
  connector from Anthropic's shared addresses.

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
| `EIDOLUM_SITE_LINKS` | off | `on` once www.eidolum.com answers again: the first page and the privacy page then link the site and its terms. |
| `EIDOLUM_TRY_RATE_PER_MINUTE` | 20 | Checks one address may run from the first page per minute (`/try`, examples and button counts share it). |
| `EIDOLUM_TRY_RATE_CEILING` | 60 | Checks the first page takes per minute for everyone. One check reads one API stock page per symbol (at most 10) plus a 7-day summary every 5 minutes; answers are kept 5 minutes per symbol set. The site key gives about 1,200 stock pages a minute (20 buckets of 60), shared with the plug-in's own calls and the site; 60 checks of 10 symbols use at most half. |
| `EIDOLUM_TRY_WARM` | on | Refreshes the first page's three examples every hour (9 stock pages). `off` = the page shows the box alone. |
| `EIDOLUM_CHATGPT_ON` | off | Shows the ChatGPT block on the first page. Turn on only once ChatGPT's directory has accepted the app. |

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

## Order rule: the API's video save switch first

This plug-in version asks the API not to save unknown videos (`save=0`), and
its privacy text says a plug-in video check saves nothing. That is only true
once backend PR 168 is live on the API. So: merge and deploy PR 168 **before**
this plug-in version is hosted or published. Then run the hosted check with
`video_save_check` on: its step "An unknown video is not saved" must pass.
Do not turn that input on before PR 168 is live: against the old API the
lookup itself saves the check's made-up video id on the requested list.

## Check after any change

- **On demand:** run the GitHub workflow **MCP hosted check** with the address ending in
  `/mcp-test` and questions "all". `/mcp-test` gives the same answers as `/mcp`, but its
  usage pings count as Eidolum's tests, not people's.
- **Weekly:** **MCP live check** keeps running the plug-in inside GitHub against the API.
