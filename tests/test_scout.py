import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scout as S


def g(**kw):
    base = dict(name="Test", deadline=(date.today() + timedelta(days=7)).isoformat(),
                prize_usd=1000, cost="free", effort_hours=10, status="candidate")
    return S.Garapan(**{**base, **kw})


def test_deposit_is_auto_skip_even_with_huge_prize():
    v = S.score(g(cost="deposit", prize_usd=1_000_000))
    assert v.label == "SKIP" and v.score <= 5


def test_free_near_deadline_scores_gas():
    v = S.score(g())
    assert v.label == "GAS" and v.score >= 65


def test_past_deadline_is_lewat():
    v = S.score(g(deadline=(date.today() - timedelta(days=1)).isoformat()))
    assert v.label == "LEWAT"


def test_unknown_cost_penalized_but_not_skipped():
    assert S.score(g(cost="unknown")).score < S.score(g(cost="free")).score


def test_today_answer_picks_one_next_step():
    items = [g(name="Jauh", deadline=(date.today() + timedelta(days=60)).isoformat()),
             g(name="Dekat", next_step="Submit sekarang")]
    ans = S.today_answer(items)
    assert ans["pick"] is not None and "Next step:" in ans["answer"]


def test_parse_candidate_extracts_prize_and_deposit():
    c = S.parse_candidate("Big contest $50k prize", "entry fee required, deposit $10",
                          "https://example.com", "tavily")
    assert c.prize_usd == 50_000 and c.cost == "deposit"
    assert S.score(c).label == "SKIP"


def test_parse_candidate_free():
    c = S.parse_candidate("Hackathon $2,500", "free to enter, no deposit",
                          "https://example.com", "tavily")
    assert c.prize_usd == 2_500 and c.cost == "free"


def test_today_never_picks_lewat():
    items = [g(name="Sudah lewat", deadline=(date.today() - timedelta(days=3)).isoformat()),
             g(name="Masih jalan")]
    ans = S.today_answer(items)
    assert ans["pick"]["name"] == "Masih jalan"


def test_parse_candidate_past_date_is_unverified_not_lewat():
    c = S.parse_candidate("Hackathon $1,000", "posted 2020-01-01, free to enter",
                          "https://example.com", "tavily")
    assert c.days_left > 0 and "belum terverifikasi" in c.notes


def test_parse_mcp_sse_body():
    body = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n'
    assert S._parse_mcp_body(body)["result"]["ok"] is True
    assert S._parse_mcp_body('{"result": 1}') == {"result": 1}
    assert S._parse_mcp_body("") == {}


def test_discovery_prefers_connected_candidate():
    # `find tavily` ranks the unconnected API-key variant first; the
    # connected Tavily MCP connector hides under candidates.
    found = {"match": "available", "connector": {"provider": "tavily"},
             "candidates": [{"match": "connected",
                             "connector": {"provider": "tavily_mcp",
                                           "gateway_base_url": "http://gw"}}]}
    picked = S._connected_from(found)
    assert picked["connector"]["provider"] == "tavily_mcp"


def test_seed_loads_and_ranks():
    items = S.load()
    assert len(items) >= 10
    ranked = S.rank(items)
    assert ranked[0][1].score >= ranked[-1][1].score
    # the deposit trap in the seed must rank last-ish with SKIP
    trap = [v for item, v in ranked if item.cost == "deposit"]
    assert trap and all(v.label == "SKIP" for v in trap)
