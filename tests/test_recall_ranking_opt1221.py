"""Recall ordering: relevance × source trust × freshness with history protection."""
from datetime import datetime, timezone, timedelta

from agent.recall_ranking import freshness, trust, score, rank_recalled, strip_rank_fields

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)


def _iso(days_ago):
    return (NOW - timedelta(days=days_ago)).isoformat()


def test_freshness_decays_with_half_life_and_clamps():
    assert freshness(_iso(0), NOW) == 1.0
    assert 0.49 <= freshness(_iso(180), NOW) <= 0.51
    assert freshness(_iso(3650), NOW) == 0.4
    assert freshness("", NOW) == 0.8
    assert freshness("not-a-date", NOW) == 0.8


def test_trust_ranks_explicit_over_archive():
    assert trust({"type": "explicit"}) > trust({"type": "episodic"}) > trust({"type": "archived_user_statement"})
    assert trust({"type": "episodic", "source_ref": "codex:tier1"}) >= 0.9


def test_rank_keeps_tier0_first_and_prefers_fresh_semantic():
    items = [
        {"type": "archived_user_statement", "content": "old quote", "importance": 0.7,
         "updated_at": _iso(400), "source_ref": "history:2025-01-01"},
        {"type": "semantic", "content": "fresh fact", "importance": 0.9,
         "updated_at": _iso(5), "source_ref": "codex:pref"},
        {"type": "tier0_summary", "content": "summary", "importance": 1.0, "updated_at": _iso(1)},
    ]
    ranked = rank_recalled(items, now=NOW)
    assert ranked[0]["type"] == "tier0_summary"
    assert ranked[1]["content"] == "fresh fact"
    assert ranked[2]["content"] == "old quote"


def test_history_query_promotes_archive_hit_into_window():
    items = [
        {"type": "semantic", "content": "fact " + str(i), "importance": 1.0,
         "updated_at": _iso(1), "source_ref": f"codex:{i}"}
        for i in range(5)
    ] + [{"type": "archived_user_statement", "content": "半年前预算 7915",
          "importance": 0.7, "updated_at": _iso(200), "source_ref": "history:2026-06-04"}]
    normal = rank_recalled(items, history_query=False, now=NOW)
    assert normal[0]["type"] == "semantic"
    asked = rank_recalled(items, history_query=True, now=NOW)
    assert asked[0]["type"] == "archived_user_statement"
    assert asked[0]["content"].endswith("7915")


def test_rank_fields_are_stripped_and_input_untouched():
    items = [{"type": "semantic", "content": "x", "importance": 0.8,
              "updated_at": _iso(1), "_rank_relevance": 0.42}]
    ranked = strip_rank_fields(rank_recalled(items, now=NOW))
    assert "_rank_relevance" not in ranked[0]
    assert score(items[0], NOW) <= 1.0
