#!/usr/bin/env python3
"""Garapan Scout — a personal opportunity agent that lives on a Fly.io Sprite.

"Garapan" (Indonesian slang) = a side hustle / money-making opportunity:
hackathons, bug bounties, contests, grants. Garapan Scout remembers every
garapan its owner is chasing, watches the deadlines, scouts for new ones
through a Sprites connector (Tavily web search or GitHub search — the API
key never enters the Sprite), scores each opportunity, and answers the one
question that matters every morning: "hari ini garap apa?" (what do I work
on today?) with exactly one next step.

No paid model. The brain is a transparent scoring engine: urgency, prize,
cost risk (free vs deposit), effort, and eligibility. Every verdict shows
its reasons, so the owner can disagree with it.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error
from dataclasses import dataclass, field, asdict
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_FILE = Path(os.environ.get("GARAPAN_DATA", HERE / "data" / "garapan.json"))
SEED_FILE = HERE / "data" / "seed.json"

# ---------------------------------------------------------------- model

@dataclass
class Garapan:
    name: str
    deadline: str                      # ISO date YYYY-MM-DD
    prize_usd: float = 0
    cost: str = "free"                 # free | deposit | paid | unknown
    effort_hours: float = 8
    status: str = "candidate"          # candidate | active | submitted | skipped | done
    url: str = ""
    source: str = "manual"             # manual | tavily | github
    notes: str = ""
    next_step: str = ""
    id: str = ""

    def __post_init__(self):
        if not self.id:
            self.id = re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")[:48]

    @property
    def days_left(self) -> int:
        return (date.fromisoformat(self.deadline) - date.today()).days


@dataclass
class Verdict:
    score: int                         # 0..100
    label: str                         # GAS | HATI-HATI | SKIP | LEWAT
    reasons: list = field(default_factory=list)


# ---------------------------------------------------------------- scoring
# Transparent rules, tuned for an owner with no laptop budget to burn:
# a deposit requirement is an automatic SKIP no matter the prize.

def score(g: Garapan) -> Verdict:
    reasons: list[str] = []
    if g.days_left < 0:
        return Verdict(0, "LEWAT", [f"deadline lewat {-g.days_left} hari lalu"])
    if g.cost in ("deposit", "paid"):
        return Verdict(5, "SKIP", [f"butuh {g.cost} — aturan pemilik: gratis saja, jangan deposit"])
    s = 0
    # urgency: sweet spot is 2-14 days (enough time, still real)
    d = g.days_left
    if d <= 1:
        s += 18; reasons.append(f"deadline {d} hari lagi — kerjakan sekarang atau lepas")
    elif d <= 7:
        s += 30; reasons.append(f"deadline {d} hari lagi — masih sempat dikejar")
    elif d <= 30:
        s += 24; reasons.append(f"deadline {d} hari lagi — waktu cukup untuk build serius")
    elif d <= 90:
        s += 14; reasons.append(f"deadline {d} hari lagi — longgar, jangan sampai lupa")
    else:
        s += 6;  reasons.append(f"deadline {d} hari lagi — masih jauh")
    # prize (log-ish buckets)
    p = g.prize_usd
    if p >= 10000: s += 30; reasons.append(f"hadiah ${p:,.0f} — besar")
    elif p >= 1000: s += 24; reasons.append(f"hadiah ${p:,.0f}")
    elif p >= 100:  s += 16; reasons.append(f"hadiah ${p:,.0f}")
    elif p > 0:     s += 8;  reasons.append(f"hadiah ${p:,.0f} — kecil tapi nyata")
    else:           s += 2;  reasons.append("hadiah belum jelas — verifikasi dulu")
    # cost
    if g.cost == "free":
        s += 20; reasons.append("gratis, tanpa deposit/kartu")
    else:
        s += 4;  reasons.append("biaya belum terverifikasi — cek dulu sebelum gas")
    # effort efficiency: prize per hour
    if g.effort_hours > 0 and p > 0:
        rate = p / g.effort_hours
        if rate >= 200: s += 20; reasons.append(f"efisien: ~${rate:,.0f}/jam usaha")
        elif rate >= 50: s += 14; reasons.append(f"~${rate:,.0f}/jam usaha")
        elif rate >= 10: s += 8;  reasons.append(f"~${rate:,.0f}/jam usaha — lumayan")
        else: s += 3; reasons.append(f"~${rate:,.0f}/jam usaha — berat, pikir dulu")
    # already invested
    if g.status == "active":
        s += 6; reasons.append("sudah jalan — jangan berhenti di tengah")
    s = max(0, min(100, s))
    label = "GAS" if s >= 65 else "HATI-HATI" if s >= 40 else "SKIP"
    return Verdict(s, label, reasons)


def rank(items: list[Garapan]) -> list[tuple[Garapan, Verdict]]:
    live = [g for g in items if g.status not in ("skipped", "done", "submitted")]
    return sorted(((g, score(g)) for g in live), key=lambda t: -t[1].score)


def today_answer(items: list[Garapan]) -> dict:
    """The one next step for today."""
    ranked = rank(items)
    if not ranked:
        return {"answer": "Belum ada garapan aktif. Scout dulu yang baru.",
                "pick": None, "ranked": []}
    top_g, top_v = ranked[0]
    urgent = min(ranked, key=lambda t: t[0].days_left)
    pick, verdict = (urgent if 0 <= urgent[0].days_left <= 2
                     and urgent[1].label not in ("SKIP", "LEWAT")
                     else (top_g, top_v))
    step = pick.next_step or f"Buka {pick.url or pick.name} dan kerjakan langkah terkecil berikutnya."
    return {
        "answer": f"Hari ini garap: {pick.name} (skor {verdict.score}/100, {verdict.label}, "
                  f"deadline {pick.days_left} hari lagi). Next step: {step}",
        "pick": {**asdict(pick), "days_left": pick.days_left,
                 "score": verdict.score, "label": verdict.label,
                 "reasons": verdict.reasons},
        "ranked": [{**asdict(g), "days_left": g.days_left, "score": v.score,
                    "label": v.label, "reasons": v.reasons} for g, v in ranked],
    }


# ---------------------------------------------------------------- storage

def load() -> list[Garapan]:
    src = DATA_FILE if DATA_FILE.exists() else SEED_FILE
    raw = json.loads(src.read_text())
    return [Garapan(**{k: v for k, v in r.items() if k in Garapan.__dataclass_fields__})
            for r in raw]


def save(items: list[Garapan]) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps([asdict(g) for g in items], indent=2, ensure_ascii=False))


# ---------------------------------------------------------------- connector
# Sprites connectors: the credential stays in Fly's gateway, never on the
# Sprite. Inside a Sprite, `sprite-env connectors find <provider>` prints
# JSON {match, connector: {gateway_base_url, ...}, candidates: [...]}.
# We call the gateway with NO Authorization header — the gateway identifies
# this Sprite and injects the credential.
#
# Verified live 2026-12-26: the connected Tavily connector is the OAuth
# "tavily_mcp" variant. `find tavily` ranks the (unconnected) API-key
# variant first with match=available and lists the connected MCP one under
# candidates, so discovery must query tavily_mcp and also scan candidates.

def _connected_from(found: dict) -> dict | None:
    if found.get("match") == "connected" and (found.get("connector") or {}).get("gateway_base_url"):
        return found
    for cand in found.get("candidates", []):
        if cand.get("match") == "connected" and (cand.get("connector") or {}).get("gateway_base_url"):
            return cand
    return None


def discover_connector(provider: str) -> dict | None:
    env_url = os.environ.get(f"{provider.upper()}_GATEWAY_URL")
    if env_url:
        return {"match": "connected",
                "connector": {"gateway_base_url": env_url.rstrip("/"), "provider": provider}}
    queries = [provider]
    if provider == "tavily":
        queries = ["tavily_mcp", "tavily"]
    last = None
    for query in queries:
        try:
            out = subprocess.run(["sprite-env", "connectors", "find", query],
                                 capture_output=True, text=True, timeout=20)
            if out.returncode == 0 and out.stdout.strip():
                found = json.loads(out.stdout)
                last = found
                connected = _connected_from(found)
                if connected:
                    return connected
        except (FileNotFoundError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return None
    return last


def _gateway_call(base: str, path: str, payload: dict | None = None) -> dict:
    url = base.rstrip("/") + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json",
                                          "Accept": "application/json",
                                          "User-Agent": "garapan-scout/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def _parse_mcp_body(body: str) -> dict:
    """MCP Streamable HTTP replies are JSON or SSE (`data: {...}` lines)."""
    body = body.strip()
    if not body:
        return {}
    if body.startswith("{"):
        return json.loads(body)
    result = {}
    for line in body.splitlines():
        if line.startswith("data:"):
            result = json.loads(line[5:].strip())
    return result


def tavily_mcp_search(base: str, query: str, max_results: int = 5) -> list[dict]:
    """One cheap basic search via the Tavily MCP connector (gateway + /mcp).

    Basic search depth only — never tavily_research, which can burn up to
    250 credits per call. Still no Authorization header: Fly's gateway
    injects the OAuth credential.
    """
    url = base.rstrip("/") + "/mcp"
    session: dict = {}
    counter = [0]

    def rpc(method: str, params: dict | None = None, notification: bool = False) -> dict:
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if not notification:
            counter[0] += 1
            payload["id"] = counter[0]
        if params is not None:
            payload["params"] = params
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   "User-Agent": "garapan-scout/1.0"}
        if session.get("id"):
            headers["Mcp-Session-Id"] = session["id"]
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                session["id"] = sid
            return _parse_mcp_body(resp.read().decode())

    rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "garapan-scout", "version": "1.0"}})
    rpc("notifications/initialized", {}, notification=True)
    reply = rpc("tools/call", {"name": "tavily_search",
                               "arguments": {"query": query,
                                             "search_depth": "basic",
                                             "max_results": max_results}})
    if reply.get("error"):
        raise RuntimeError(f"tavily_search error: {reply['error']}")
    for item in (reply.get("result") or {}).get("content", []):
        text = item.get("text") or ""
        if text.strip().startswith("{"):
            return json.loads(text).get("results", [])
    return []


PRIZE_RE = re.compile(r"\$\s?([\d][\d,]*(?:\.\d+)?)\s?(k|m|million|thousand)?", re.I)
DEPOSIT_WORDS = ("deposit", "entry fee", "registration fee", "pay to enter", "stake required")
FREE_WORDS = ("free to enter", "free entry", "no entry fee", "free registration", "no deposit")


def parse_candidate(title: str, text: str, url: str, source: str) -> Garapan:
    blob = f"{title} {text}".lower()
    prize = 0.0
    for amount, mult in PRIZE_RE.findall(blob):
        val = float(amount.replace(",", ""))
        if mult.lower() in ("k", "thousand"): val *= 1_000
        if mult.lower() in ("m", "million"): val *= 1_000_000
        prize = max(prize, val)
    cost = "unknown"
    # check free phrases first: "no deposit" / "no entry fee" contain deposit words
    scrubbed = blob
    for w in FREE_WORDS:
        scrubbed = scrubbed.replace(w, "")
    if any(w in scrubbed for w in DEPOSIT_WORDS): cost = "deposit"
    elif any(w in blob for w in FREE_WORDS): cost = "free"
    # deadline guess: first ISO-ish date in text, else +30d placeholder flagged in notes
    m = re.search(r"(20\d\d)-(\d{2})-(\d{2})", text)
    deadline = m.group(0) if m else ""
    notes = (text[:240].strip())
    # A date already past in search snippets is usually the post date, not
    # the deadline — treat it as unverified instead of instantly LEWAT.
    if deadline and date.fromisoformat(deadline) < date.today():
        deadline = ""
    if not deadline:
        from datetime import timedelta
        deadline = (date.today() + timedelta(days=30)).isoformat()
        notes += " [deadline belum terverifikasi — cek halaman resmi]"
    return Garapan(name=title.strip()[:90], deadline=deadline, prize_usd=prize,
                   cost=cost, url=url, source=source, notes=notes,
                   next_step="Verifikasi deadline, hadiah, dan gratis/deposit di halaman resmi.")


def scout(query: str = "free online hackathon bug bounty contest prize January 2027") -> dict:
    """Scout new garapan through a Sprites connector. Tavily first, GitHub second."""
    errors = []
    for provider in ("tavily", "github"):
        found = discover_connector(provider)
        if not found:
            errors.append(f"{provider}: sprite-env tidak tersedia (bukan di dalam Sprite?)")
            continue
        if found.get("match") != "connected":
            nxt = (found.get("connector") or {}).get("next_step") or found.get("next_step") or ""
            errors.append(f"{provider}: match={found.get('match')} {nxt}".strip())
            continue
        base = found["connector"]["gateway_base_url"]
        actual = found["connector"].get("provider") or provider
        try:
            if provider == "tavily" and actual == "tavily_mcp":
                results = tavily_mcp_search(base, query, max_results=5)
                cands = [parse_candidate(r.get("title", ""), r.get("content", ""),
                                         r.get("url", ""), "tavily")
                         for r in results]
            elif provider == "tavily":
                res = _gateway_call(base, "/search",
                                    {"query": query, "max_results": 5, "search_depth": "basic"})
                cands = [parse_candidate(r.get("title", ""), r.get("content", ""),
                                         r.get("url", ""), "tavily")
                         for r in res.get("results", [])]
            else:
                from urllib.parse import quote
                res = _gateway_call(base, f"/search/repositories?q={quote('hackathon prize')}"
                                          "&sort=updated&per_page=8")
                cands = [parse_candidate(r.get("full_name", ""), r.get("description") or "",
                                         r.get("html_url", ""), "github")
                         for r in res.get("items", [])]
            return {"provider": provider, "candidates": cands, "errors": errors}
        except (urllib.error.URLError, KeyError, json.JSONDecodeError, RuntimeError) as e:
            errors.append(f"{provider}: panggilan gateway gagal: {e}")
    return {"provider": None, "candidates": [], "errors": errors}


# ---------------------------------------------------------------- CLI

def cmd_today() -> None:
    items = load()
    print(today_answer(items)["answer"])
    print()
    for g, v in rank(items):
        print(f"[{v.score:3d} {v.label:9s}] {g.name} — {g.days_left} hari, "
              f"${g.prize_usd:,.0f}, {g.cost}, {g.status}")


def cmd_scout(query: str) -> None:
    result = scout(query)
    if result["provider"] is None:
        print("Connector belum terhubung. Detail:")
        for e in result["errors"]:
            print(" -", e)
        print("Hubungkan Tavily atau GitHub di dashboard Fly (Sprites > Connectors), "
              "lalu jalankan lagi. Agent tidak pernah melihat API key-nya.")
        return
    items = load()
    known = {g.id for g in items}
    added = 0
    for c in result["candidates"]:
        v = score(c)
        print(f"[{v.score:3d} {v.label:9s}] {c.name} — ${c.prize_usd:,.0f}, {c.cost} ({c.url})")
        if c.id not in known:
            items.append(c); added += 1
    save(items)
    print(f"\nVia connector {result['provider']}: {len(result['candidates'])} kandidat, "
          f"{added} baru disimpan.")


def cmd_add(argv: list[str]) -> None:
    # add "Nama" 2027-01-31 1000 free 8 https://...
    name, deadline = argv[0], argv[1]
    g = Garapan(name=name, deadline=deadline,
                prize_usd=float(argv[2]) if len(argv) > 2 else 0,
                cost=argv[3] if len(argv) > 3 else "unknown",
                effort_hours=float(argv[4]) if len(argv) > 4 else 8,
                url=argv[5] if len(argv) > 5 else "", status="active")
    items = load(); items.append(g); save(items)
    v = score(g)
    print(f"Ditambah: {g.name} — skor {v.score} ({v.label})")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "today"
    if cmd == "today": cmd_today()
    elif cmd == "scout": cmd_scout(" ".join(sys.argv[2:]) or
                                   "free online hackathon bug bounty contest prize January 2027")
    elif cmd == "add": cmd_add(sys.argv[2:])
    elif cmd == "serve":
        from server import serve
        serve(int(sys.argv[2]) if len(sys.argv) > 2 else 8080)
    else:
        print(__doc__); sys.exit(2)
