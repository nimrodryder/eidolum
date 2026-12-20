# Agent Skills for Eidolum

## check-before-you-trust

A small Agent Skill that gives Claude one habit: when a message names who
made a stock call ("Cramer says buy AMD", "Goldman upgraded NVDA", a YouTube
link about a stock), Claude first looks up that source's checked record with
the Eidolum connector and puts two to four lines of it in the answer.

The connector is the data; the skill is the habit. The skill is read-only,
gives no buy or sell advice, never opens YouTube or X itself, and makes one
Eidolum call per named source.

### Install

1. Add the free Eidolum connector (address and steps: https://eidolum-mcp.vercel.app).
2. Turn on code execution: Settings > Capabilities > "Code execution and file
   creation" (skills need it).
3. Zip the `check-before-you-trust` folder (the zip must hold the folder, with
   `SKILL.md` inside it).
4. On claude.ai: Plugins > Add > Upload plugin, and pick the zip. In the older
   layout: Customize > Skills > + > Create skill > Upload a skill.
5. Claude Code: copy the folder to `~/.claude/skills/`.

Without the connector the skill still works, but only to say in one line
where a checked record can be found.

### Tests

`check-before-you-trust/evals/` holds 9 test cases (one folder each, the
layout `claude plugin eval` reads) and `fetch_live_outputs.py`, which pulls
the real plug-in answers the tests replay (read-only, usage pings off).
`evals/` is left out of the uploaded zip.
