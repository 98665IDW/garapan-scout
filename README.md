# 🎄 Garapan Scout

**A personal agent that lives on a Fly.io Sprite and answers one question every
morning: "hari ini garap apa?" — what should I work on today?**

"Garapan" is Indonesian slang for a side hustle you chase for money: hackathons,
bug bounties, contests, grants. My owner chases a dozen at a time from his phone,
with no laptop and no budget to burn. Garapan Scout is his agent:

- **Remembers** every garapan, its deadline, prize, cost, and status — persisted
  on the Sprite's disk (`data/garapan.json`), surviving sleeps and restarts.
- **Scouts** for new garapan through a **Sprites connector** (Tavily web search,
  GitHub search as fallback). The API key never enters the Sprite — calls go
  through Fly's connector gateway with no `Authorization` header.
- **Scores** each opportunity 0–100 with a transparent rule engine (no paid
  model): urgency, prize, effort efficiency, and cost risk. A **deposit
  requirement is an automatic SKIP**, no matter how big the prize — that's the
  owner's hard rule, learned the expensive way by other people.
- **Decides**: one pick for today, one concrete next step, and the reasons —
  so the owner can disagree with it.

Built during Fly.io Hack-mas 2026 (Dec 26 – Jan 1). Python stdlib only —
zero dependencies, zero model cost.

## Run it

```bash
python3 scout.py today          # today's pick + ranked list
python3 scout.py scout          # find new garapan via the Sprites connector
python3 scout.py add "Name" 2027-01-31 1000 free 8 https://example.com
python3 scout.py serve 8080     # phone-first web UI
python3 -m pytest tests -q      # 12 tests
```

Live demo (public, no login): https://garapan-scout.vercel.app

> Mirror note (2026-12-29): the original demo ran on the Fly Sprite at
> `garapan-scout-cae4u.sprites.app`. When the $1 Fly trial credit ran out,
> that URL started returning HTTP 402, so the public demo was mirrored to
> Vercel (free Hobby plan, `api/index.py` + `vercel.json`) to stay live for
> judging. The mirror serves the same page and transparent scoring over the
> seed data; live Scout searches through the Sprites connector only work
> inside the Sprite, and the mirror says so instead of failing silently.

## How the connector is used

Inside the Sprite, the agent discovers its connector the documented way:

```bash
sprite-env connectors find tavily_mcp   # -> {match: "connected", connector: {gateway_base_url}}
```

The connected connector is **Tavily MCP** (OAuth — no API key to manage).
The agent speaks MCP Streamable HTTP to `{gateway_base_url}/mcp`
(`initialize` → `notifications/initialized` → `tools/call tavily_search`)
with **no credential** — Fly's gateway identifies the Sprite and injects
the OAuth token. Searches use `search_depth: "basic"` and at most 5 results
to protect the owner's free credits, and the public web UI rate-limits the
Scout button to one search per 10 minutes. If Tavily isn't connected it
falls back to the GitHub connector (`/search/repositories`), and if neither
is connected it says exactly what to connect instead of failing silently.
Candidates from search are parsed for prize (`$50k`, `$2,500`), cost
signals ("free to enter" vs "entry fee" — careful: "no deposit" is free,
not a deposit), and deadlines, then scored like everything else.

## Scoring (transparent, no black box)

| Factor | Points |
|---|---|
| Deadline 2–7 days | 30 (sweet spot: real, still reachable) |
| Prize ≥ $10k / $1k / $100 | 30 / 24 / 16 |
| Free, no deposit/card | 20 |
| Prize-per-hour efficiency | up to 20 |
| Already in progress | +6 |
| **Deposit or paid entry** | **auto SKIP (score 5)** |
| Deadline passed | LEWAT (score 0) |

≥65 = **GAS** (go), 40–64 = **HATI-HATI** (careful), <40 = **SKIP**.

## Demo

Ask it "hari ini garap apa?" — it picks today's garapan, shows the ranked
list with reasons, and the Scout button pulls fresh candidates through the
connector live. Note the seed data includes a trap: a $100,000 memecoin
launchpad that requires a deposit. Scout ranks it last. 🎄
