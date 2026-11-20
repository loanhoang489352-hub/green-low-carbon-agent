"""Isolated behavior checks for profile evidence, intake, feedback and memory."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from agent.skills.profile_intake_skill import ProfileIntakeSkill
from agent.skills.profile_mining_skill import ProfileMiningSkill
from agent.skills.skill import SkillContext, SkillExecutor
from db.connection import close_all
from feedback.profile_subscriber import _update_profile_preferences
from server.router import RouterRegistry
from server.routers.onboarding import register_onboarding_routes
from server.routers.profile import register_profile_routes
from user_profile.conversation_facts import apply_explicit_profile_updates
from user_profile.domains import build_domain_summary, profile_memory_context
from user_profile.dynamic_updater import DynamicProfileUpdater
from user_profile.memory_bridge import sync_profile_memory
from user_profile.onboarding import submit_progressive_onboarding
from user_profile.personalized_recommender import PersonalizedRecommendationEngine
from user_profile.user_profile import UserProfileManager


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.delenv("OBSIDIAN_VAULT_PATH", raising=False)
    instance = UserProfileManager(tmp_path / "profiles.db")
    instance.create_profile("alice")
    yield instance
    close_all()


def read_raw(manager, uid="alice"):
    with sqlite3.connect(manager.db_path) as db:
        return json.loads(db.execute("SELECT profile_data FROM user_profiles WHERE user_id=?", (uid,)).fetchone()[0])


def test_explicit_facts_are_persisted_by_domain_and_queryable_after_restart(manager):
    receipt = apply_explicit_profile_updates(manager, "alice",
        "我家有3口人，我家住在上海市浦东新区，我每天坐地铁上班，我吃素，我优先买二手，我希望回答简短")
    assert receipt["saved"]
    reloaded = UserProfileManager(manager.db_path).get_profile("alice", refresh=True)
    assert reloaded["behavior_profile"]["travel_habits"]["commute_mode"] == "subway"
    assert reloaded["behavior_profile"]["diet_habits"]["dietary_preference"] == "vegetarian"
    assert reloaded["behavior_profile"]["consumption_habits"]["purchase_preference"] == "secondhand"
    assert reloaded["preferences"]["response_length"] == "short"
    assert receipt["memory_snapshot"]["confirmed"]["home_energy"]["family_size"] == 3
    with sqlite3.connect(manager.db_path) as db:
        assert db.execute("SELECT source,status FROM profile_fact_evidence WHERE user_id=? AND field=? ORDER BY version DESC LIMIT 1",
            ("alice", "travel.commute_mode")).fetchone() == ("chat_explicit", "confirmed")
        payload = json.loads(db.execute("SELECT payload FROM profile_graph_nodes WHERE user_id=? AND node_id=?",
            ("alice", "profile_travel_commute_mode")).fetchone()[0])
        assert payload["properties"]["value"] == "subway"


@pytest.mark.parametrize("message", [
    "我每天坐地铁上班好吗？", "如果我家有5口人，我每天开车上班", "比如我吃素，我家有空调",
    "朋友说我家有5口人", "我听说有人坐地铁上班", "我以前吃素", "我可能每天开车上班",
    "上海地铁怎么走", "我说的是“我家有5口人”这个例子", "我对骑行不感兴趣",
])
def test_questions_examples_and_uncertain_statements_do_not_update_facts(manager, message):
    before = deepcopy(read_raw(manager))
    receipt = apply_explicit_profile_updates(manager, "alice", message)
    assert not receipt["saved"]
    assert read_raw(manager) == before


def test_conflicting_facts_in_one_message_require_clarification(manager):
    result = apply_explicit_profile_updates(manager, "alice", "我每天坐公交上班，我每天骑车上班")
    assert not result["saved"]
    assert not manager.get_profile("alice")["behavior_profile"]["travel_habits"]


def test_explicit_household_continuation_and_idempotent_corrections(manager):
    first = apply_explicit_profile_updates(manager, "alice", "我家在北京，3口人，有空调和冰箱，月电费300元")
    assert first["saved"]
    usage = manager.get_profile("alice")["behavior_profile"]["home_energy_usage"]
    assert usage["family_size"] == 3 and usage["monthly_electricity_bill"] == 300
    assert usage["appliances"] == ["ac", "fridge"]
    assert not apply_explicit_profile_updates(manager, "alice", "我家在北京，3口人，有空调和冰箱，月电费300元")["saved"]
    correction = apply_explicit_profile_updates(manager, "alice", "我家现在有2口人")
    assert correction["memory_snapshot"]["confirmed"]["home_energy"]["family_size"] == 2


def test_defaults_and_legacy_values_never_enter_confirmed_memory(manager):
    manager.update_profile("alice", {"behavior_profile": {"travel_habits": {"commute_mode": "drive"}}})
    profile = manager.get_profile("alice")
    snapshot = profile_memory_context(profile)
    assert snapshot["confirmed"]["travel"] == {}
    assert snapshot["confirmed"]["preferences"] == {}
    view = build_domain_summary(profile)
    assert next(item for item in view["domains"]["travel"]["fields"] if item["field"] == "commute_mode")["status"] == "unconfirmed"


def test_interest_scores_survive_restart_and_are_user_isolated(tmp_path):
    try:
        first = DynamicProfileUpdater(tmp_path / "learning.db")
        first.analyze_message("alice", "节能节电省电", "KNOWLEDGE_QUERY")
        score = dict(first.get_learned_interests("alice"))["energy_saving"]
        second = DynamicProfileUpdater(tmp_path / "learning.db")
        assert dict(second.get_learned_interests("alice"))["energy_saving"] == score
        assert second.get_learned_interests("bob") == []
        second.analyze_message("alice", "节能节电省电", "KNOWLEDGE_QUERY")
        assert dict(second.get_learned_interests("alice"))["energy_saving"] > score
        second.clear_user_data("alice")
        assert first.get_learned_interests("alice") == []
    finally:
        close_all()


def test_question_is_topic_evidence_but_never_an_action_report(tmp_path):
    try:
        updater = DynamicProfileUpdater(tmp_path / "learning.db")
        analysis = updater.analyze_message("alice", "如果我改坐地铁并且节电，是否算低碳？", "QUESTION")
        assert analysis["interest_status"] == "inferred"
        assert analysis["action_reports"] == [] and analysis["behavior_indicators"] == []
    finally:
        close_all()


def test_feedback_changes_ranking_complexity_and_personalization_input(manager):
    _update_profile_preferences("alice", "like", comment="家庭节能", message_id="m1", manager=manager)
    _update_profile_preferences("alice", "dislike", reason="too_complex", message_id="m2", manager=manager)
    profile = UserProfileManager(manager.db_path).get_profile("alice")
    recommendations = PersonalizedRecommendationEngine().generate_recommendations(profile, count=2)
    assert recommendations and recommendations[0].category == "家居"
    assert all(item.difficulty == "easy" for item in recommendations)
    context = manager.get_personalization_context("alice")
    assert context["feedback_preferences"]["prefer_simple"] is True
    assert context["feedback_preferences"]["liked_categories"] == ["家居"]
    _update_profile_preferences("alice", "remove_dislike", message_id="m2", manager=manager)
    assert manager.get_personalization_context("alice")["feedback_preferences"]["prefer_simple"] is False


def test_feedback_replacement_removes_previous_preference(manager):
    _update_profile_preferences("alice", "dislike", reason="too_complex", message_id="same", manager=manager)
    _update_profile_preferences("alice", "like", comment="出行", message_id="same", manager=manager)
    context = manager.get_personalization_context("alice")["feedback_preferences"]
    assert context["prefer_simple"] is False and context["liked_categories"] == ["出行"]


def test_comment_does_not_remove_like_on_the_same_message(manager):
    _update_profile_preferences("alice", "like", comment="家庭节能", message_id="same", manager=manager)
    _update_profile_preferences("alice", "comment", comment="谢谢", message_id="same", manager=manager)
    assert manager.get_personalization_context("alice")["feedback_preferences"]["liked_categories"] == ["家居"]


def test_confirmed_interests_rank_above_inferred_interests_and_rejections_win(manager):
    submit_progressive_onboarding(manager, "alice", {"primary_interests": ["energy_saving"]})
    manager.update_profile("alice", {"preference_learning": {"inferred_interests": ["diet_eco"]}})
    engine = PersonalizedRecommendationEngine()
    assert engine.generate_recommendations(manager.get_profile("alice"), count=1)[0].category == "家居"
    manager.update_profile("alice", {"preference_learning": {"rejected_topics": ["energy_saving"]}})
    assert engine.generate_recommendations(manager.get_profile("alice"), count=1)[0].category == "饮食"
    context = manager.get_personalization_context("alice")
    assert context["inferred_interests"] == ["diet_eco"] and context["inferred_interest_status"] == "inferred"


def test_rag_suggestion_uses_confirmed_interests_more_than_inferred(manager):
    submit_progressive_onboarding(manager, "alice", {"primary_interests": ["energy_saving"]})
    manager.update_profile("alice", {"preference_learning": {"inferred_interests": ["diet_eco"]}})
    result = PersonalizedRecommendationEngine().augment_with_rag([], manager.get_profile("alice"), [
        {"content": "低碳饮食与素食指南", "source": "diet.md"},
        {"content": "家庭节能和节电指南", "source": "energy.md"}])
    assert result[0].personalization_context["doc_source"] == "energy.md"


def test_explicit_rejected_domains_are_not_reintroduced_by_fallback(manager):
    manager.update_profile("alice", {"preference_learning": {"rejected_topics": ["low_carbon_travel", "energy_saving"]}})
    recommendations = PersonalizedRecommendationEngine().generate_recommendations(manager.get_profile("alice"), count=3)
    assert all(item.category not in ("出行", "家居") for item in recommendations)


def test_progressive_intake_has_eight_voluntary_fields_and_keeps_skipped_values(manager):
    questions = manager.get_onboarding_questions(version=2)
    assert len(questions) == 8 and all(question["required"] is False for question in questions)
    assert "income_level" not in {question["field"] for question in questions}
    manager.update_basic_info("alice", {"age_group": "26-35", "region": "北京"})
    result = submit_progressive_onboarding(manager, "alice", {"commute_mode": "bike", "family_size": 2}, ["region"])
    assert result["completed"] and result["version"] == 2
    persisted = read_raw(manager)
    assert persisted["basic_info"]["region"] == "北京" and persisted["basic_info"]["age_group"] == "26-35"
    assert persisted["behavior_profile"]["travel_habits"]["_evidence"]["commute_mode"]["source"] == "user_form"
    assert len(manager.get_onboarding_questions()) == 8


def test_region_choices_include_cities_and_optional_districts(manager):
    region = manager.get_onboarding_questions(version=2)[0]
    assert region['type'] == 'region_select'
    shanghai = next(item for item in region['options'] if item['name'] == '上海市')
    assert len(shanghai['children']) == 1
    assert any(item['name'] == '浦东新区' for item in shanghai['children'][0]['children'])
    guangdong = next(item for item in region['options'] if item['name'] == '广东省')
    dongguan = next(item for item in guangdong['children'] if item['name'] == '东莞市')
    assert not dongguan['children'], 'The picker stops at city/district, never street or address'
    hainan = next(item for item in region['options'] if item['name'] == '海南省')
    assert any(item['name'] == '文昌市' for item in hainan['children'])
    assert not any(item['name'] == '省直辖县级行政区划' for item in hainan['children'])
    result = submit_progressive_onboarding(manager, 'alice', {'region': '上海市浦东新区'})
    assert result['saved'] and read_raw(manager)['basic_info']['region'] == '上海市浦东新区'


def test_other_priority_is_saved_verbatim_as_confirmed_preference(manager):
    text = '照顾老人，避免长时间步行'
    submit_progressive_onboarding(manager, 'alice', {'priority': {'choice': 'other', 'text': ' ' + text + ' '}})
    usage = read_raw(manager)['behavior_profile']['home_energy_usage']
    assert usage['priority'] == text
    assert usage['_evidence']['priority']['value'] == text
    assert usage['_evidence']['priority']['source'] == 'user_form'
    submit_progressive_onboarding(manager, 'alice', {'priority': 'money'})
    assert read_raw(manager)['behavior_profile']['home_energy_usage']['priority'] == 'money'
    submit_progressive_onboarding(manager, 'alice', {'priority': {'choice': 'other', 'text': '🙂' * 120}})
    assert read_raw(manager)['behavior_profile']['home_energy_usage']['priority'] == '🙂' * 120


@pytest.mark.parametrize('value', [
    {'choice': 'other', 'text': '   '}, {'choice': 'other', 'text': '长' * 121},
    {'choice': 'other', 'text': 3}, {'choice': 'other', 'text': 'a\x00b'},
    {'choice': 'other', 'text': 'a\nb'}, {'choice': 'money', 'text': 'x'},
    {'choice': 'other', 'text': 'a\u2028b'}, {'choice': 'other', 'text': 'a\u2029b'},
    {'choice': 'other', 'text': 'a\rb'}, {'choice': 'other', 'text': '🙂' * 121},
    {'choice': 'other', 'text': 'x', 'admin': True}, 'unsupported_choice',
])
def test_other_priority_invalid_input_rejects_entire_submission(manager, value):
    before = read_raw(manager)
    with pytest.raises(ValueError):
        submit_progressive_onboarding(manager, 'alice', {'region': '北京市', 'priority': value})
    assert read_raw(manager) == before


@pytest.mark.parametrize("answers", [{"family_size": True}, {"family_size": 0}, {"family_size": "3.5"},
    {"commute_mode": "airplane"}, {"appliances": ["unknown"]}, {"region": "x"}, {"admin": True}])
def test_invalid_intake_fails_before_any_write(manager, answers):
    before = read_raw(manager)
    with pytest.raises(ValueError):
        submit_progressive_onboarding(manager, "alice", answers)
    assert read_raw(manager) == before


def test_profile_and_intake_routes_use_token_identity_and_show_domain_provenance(manager):
    registry = RouterRegistry()
    register_onboarding_routes(registry)
    register_profile_routes(registry)
    sent = []
    handler = SimpleNamespace(current_user={"user_id": "alice"}, path="/api/onboarding/questions?version=2",
        agent=SimpleNamespace(profile_manager=manager, get_user_profile=lambda uid: manager.get_profile(uid)), send_json=sent.append)
    registry.find("GET", "/api/onboarding/questions").handler(handler)
    assert sent[-1]["version"] == 2
    route = registry.find("POST", "/api/onboarding/submit")
    assert route.auth_required
    route.handler(handler, {"user_id": "bob", "answers": {"region": "上海"}})
    assert sent[-1]["user_id"] == "alice"
    registry.find("GET", "/api/profile/bob").handler(handler)
    assert sent[-1]["profile_storage"]["primary"] == "sqlite_json"
    assert sent[-1]["domain_summary"]["domains"]["basic"]["confirmed_count"] >= 1
    with sqlite3.connect(manager.db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM user_profiles WHERE user_id='bob'").fetchone()[0] == 0


def test_both_skills_are_mounted_and_execute_real_profile_writes(manager):
    path = Path(__file__).resolve().parents[1] / "plugins" / "profile_skills.py"
    spec = importlib.util.spec_from_file_location("test_profile_plugin", path)
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    executor = SkillExecutor()
    plugin.register(SimpleNamespace(register_skill=executor.register))
    assert set(executor.list_all()) == {"profile_mining", "profile_intake"}
    for name in executor.list_all():
        assert executor.get(name).validate() == []
    result = executor.execute("profile_intake", SkillContext(user_id="alice",
        metadata={"profile_manager": manager, "answers": {"family_size": 2}}))
    assert result.success
    result = executor.execute("profile_mining", SkillContext(user_id="alice", message="我每天坐公交上班",
        metadata={"profile_manager": manager}))
    assert result.success and result.data["written_to_graph"] == 1
    assert read_raw(manager)["behavior_profile"]["travel_habits"]["commute_mode"] == "bus"


def test_candidate_skill_mode_is_read_only_even_with_explicit_fact(manager):
    before = read_raw(manager)
    result = ProfileMiningSkill().execute(SkillContext(user_id="alice", message="我家有5口人",
        metadata={"candidate_only": True, "profile_manager": manager}))
    assert result.success and result.data["written_to_graph"] == 0
    assert read_raw(manager) == before


def test_profile_memory_bridge_replaces_snapshot_and_keeps_long_term_as_reference(manager):
    writes, memories = [], []
    working = SimpleNamespace(set=lambda *args, **kwargs: writes.append((args, kwargs)) or True)
    long_term = SimpleNamespace(add_memory=lambda *args, **kwargs: memories.append((args, kwargs)) or 1)
    receipt = apply_explicit_profile_updates(manager, "alice", "我家有5口人")
    assert sync_profile_memory(manager, "alice", receipt, working, long_term) == {"working": True, "long_term": True}
    assert writes[0][0][2]["confirmed"]["home_energy"]["family_size"] == 5
    assert writes[0][1]["importance"] < .7  # Background consolidation must not promote a stale snapshot.
    assert memories[0][1]["memory_type"] == "profile_reference"
    assert "5" not in memories[0][0][1]
    no_change = apply_explicit_profile_updates(manager, "alice", "我家有5口人")
    assert sync_profile_memory(manager, "alice", no_change, working, long_term) == {"working": False, "long_term": False}
    assert len(writes) == len(memories) == 1


def test_intake_replaces_current_arrays_and_synchronizes_memory(manager):
    submit_progressive_onboarding(manager, "alice", {"appliances": ["ac", "fridge"]})
    writes = []
    working = SimpleNamespace(set=lambda *args, **kwargs: writes.append(args) or True)
    result = ProfileIntakeSkill().execute(SkillContext(user_id="alice", metadata={
        "profile_manager": manager, "answers": {"appliances": ["fridge"]}, "working_memory": working}))
    assert result.success and result.data["saved"] is True and result.data["memory_sync"]["working"] is True
    assert writes[0][2]["confirmed"]["home_energy"]["appliances"] == ["fridge"]
    repeat = ProfileIntakeSkill().execute(SkillContext(user_id="alice", metadata={
        "profile_manager": manager, "answers": {"appliances": ["fridge"]}, "working_memory": working}))
    assert repeat.success and repeat.data["updated_fields"] == []
    assert len(writes) == 1
