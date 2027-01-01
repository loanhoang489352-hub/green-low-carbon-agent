"""Real enhanced-chat path, real isolated stores, synthetic external services."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
import threading
import urllib.parse
import urllib.request

import pytest

from agent.core import GreenAgent
from agent.conversation_store import ConversationOwnershipError, ConversationStore
from agent.intent import IntentRecognizer
from agent.routing import DialogueStateStore
from memory.long_term import LongTermMemory
from memory.short_term import ShortTermMemory
from user_profile.dynamic_updater import DynamicProfileUpdater
from user_profile.user_profile import UserProfileManager


class JsonResponse:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class SyntheticProvider:
    """Only provider I/O is replaced. Real geocoding/routing parsers still run."""
    def __init__(self):
        self.requests = []
        self.guard = threading.Lock()
        self.origin_gate = None
        self.transit_unavailable = False
        self.transit_rate_limited = False
        self.driving_available = False
        self.places = {
            ("长沙南站", None): ("113.07,28.15", "长沙市", "0731"),
            ("橘子洲", None): ("112.96,28.19", "长沙市", "0731"),
            ("北京西站", None): ("116.32,39.89", "北京市", "010"),
            ("国贸", None): ("116.46,39.91", "北京市", "010"),
            ("火车站", None): ("116.42,39.90", "北京市", "010"),
            ("火车站", "长沙"): ("113.01,28.19", "长沙市", "0731"),
        }

    def open(self, request, **kwargs):
        url = getattr(request, "full_url", request)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        with self.guard:
            self.requests.append((url, query))
        if "restapi.amap.com/v3/geocode/geo" in url:
            address, city = query["address"][0], query.get("city", [None])[0]
            if self.origin_gate and city is None and address in ("长沙南站", "北京西站"):
                self.origin_gate.wait(timeout=10)
            place = self.places.get((address, city))
            return JsonResponse({"status": "1", "geocodes": [] if not place else [{
                "location": place[0], "city": place[1], "citycode": place[2],
            }]})
        if "restapi.amap.com/v3/direction/transit/integrated" in url:
            if self.transit_rate_limited:
                return JsonResponse({"status": "0", "info": "CUQPS_HAS_EXCEEDED_THE_LIMIT"})
            if self.transit_unavailable:
                return JsonResponse({"status": "1", "route": {"transits": []}})
            origin, destination = query["origin"][0], query["destination"][0]
            return JsonResponse({"status": "1", "route": {"transits": [{
                "duration": "1800", "distance": "10000", "cost": "4", "segments": [{"bus": {"buslines": [{
                    "name": "合成提供方线路", "distance": "10000", "type": "地铁",
                    "departure_stop": {"name": "合成起点站"}, "arrival_stop": {"name": "合成终点站"},
                    "polyline": origin + ";" + destination,
                }]}}],
            }]}})
        if "restapi.amap.com/v4/direction/bicycling" in url:
            return JsonResponse({"errcode": 0, "data": {"paths": []}})
        if "restapi.amap.com/v3/direction/driving" in url and self.driving_available:
            return JsonResponse({"status": "1", "route": {"paths": [{
                "duration": "1200", "distance": "10000", "steps": [{"instruction": "合成提供方驾车路线",
                "polyline": query["origin"][0] + ";" + query["destination"][0]}],
            }]}})
        if "restapi.amap.com/v3/direction/" in url:
            return JsonResponse({"status": "1", "route": {"paths": []}})
        if "api.open-meteo.com/v1/forecast" in url:
            return JsonResponse({"current_weather": {"temperature": 22, "windspeed": 5, "weathercode": 1}})
        pytest.fail("Unexpected external request: " + urllib.parse.urlsplit(url).netloc)

    def transit(self):
        return [query for url, query in self.requests if "transit/integrated" in url]


@pytest.fixture
def chat(tmp_path, monkeypatch):
    import paths
    from agent.energy import delegation, household_store
    from memory import working
    from user_profile import wiki_store, obsidian_export

    # Path substitution is configuration, not a persistence or routing mock.
    for key, value in {
        "DATA_DIR": tmp_path, "USER_PROFILES_DB": tmp_path / "profiles.db",
        "SHORT_TERM_DB": tmp_path / "short.db", "LONG_TERM_MEMORY_DB": tmp_path / "long.db",
        "HOUSEHOLDS_DB": tmp_path / "households.db", "ACCOUNTS_DB": tmp_path / "accounts.db",
    }.items():
        monkeypatch.setattr(paths, key, value)
    monkeypatch.setattr(household_store, "HOUSEHOLDS_DB", paths.HOUSEHOLDS_DB)
    monkeypatch.setattr(delegation, "HOUSEHOLDS_DB", paths.HOUSEHOLDS_DB)
    monkeypatch.setattr(wiki_store, "CONFIG_PATH", tmp_path / "wiki-disabled.json")
    monkeypatch.setattr(obsidian_export, "CONFIG_PATH", tmp_path / "wiki-disabled.json")
    monkeypatch.setattr(working, "WORKSPACE_SNAPSHOT_DIR", tmp_path / "working")
    monkeypatch.setattr(working, "_working_memory_instance", None)
    monkeypatch.setattr(ConversationStore, "_instance", None)
    monkeypatch.setattr(LongTermMemory, "_compute_embedding_blob", lambda *a: None)
    for key, value in {"UNDERSTANDING_MODE": "rules", "JEV_ROUTING_MODE": "off", "LLM_MOCK": "true",
                       "USE_LANGGRAPH": "false", "USE_REACT": "false", "GAODE_API_KEY": "synthetic-provider-key"}.items():
        monkeypatch.setenv(key, value)
    with closing(sqlite3.connect(paths.HOUSEHOLDS_DB)) as db:
        db.execute("CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY,profile_json TEXT NOT NULL,delegation_level INTEGER DEFAULT 1,updated_at TEXT NOT NULL)")
        db.execute("CREATE TABLE household_plans(plan_id TEXT PRIMARY KEY,user_id TEXT,plan_json TEXT,status TEXT)")
        db.commit()
    result = GreenAgent.__new__(GreenAgent)
    result.use_llm = False
    result.use_langgraph = False
    result.langgraph_agent = None
    result.intent_recognizer = IntentRecognizer()
    result.profile_manager = UserProfileManager(paths.USER_PROFILES_DB)
    result.dynamic_updater = DynamicProfileUpdater(paths.USER_PROFILES_DB)
    result.short_term_memory = ShortTermMemory(paths.SHORT_TERM_DB)
    result.long_term_memory = LongTermMemory(paths.LONG_TERM_MEMORY_DB)
    result._dialogue_store = DialogueStateStore(tmp_path / "dialogue.db")
    result.conversation_store = ConversationStore()
    result.active_conversations = result.conversation_store._conversations
    result.user_conversations = result.conversation_store._user_index
    result.profile_manager.create_profile("synthetic-a")
    result.profile_manager.create_profile("synthetic-b")
    provider = SyntheticProvider()
    monkeypatch.setattr(urllib.request, "urlopen", provider.open)
    yield result, provider
    from db.connection import close_all
    close_all()


def assert_saved_turn(agent, user_id, result, message, *, turns=1):
    assert result.personalization_info["conversation_commit"] == {"status": "saved", "saved": True}
    assert result.personalization_info["understanding"]["domain"] == "travel"
    assert result.personalization_info["understanding"]["act"] == "plan"
    # Reopen SQLite-backed STM, rather than merely accepting the live cache.
    reloaded = ShortTermMemory(agent.short_term_memory.db_path)
    history = reloaded.get_conversation_history(result.conversation_id)
    assert len(history) == turns * 2
    assert [(item["role"], item["content"]) for item in history[-2:]] == [("user", message), ("assistant", result.message)]
    assert reloaded.metadata[result.conversation_id]["user_id"] == user_id


def test_old_itinerary_atoms_flow_through_real_enhanced_entry(chat):
    agent, provider = chat
    first_text = "长沙2日游路线推荐"
    first = agent.chat_enhanced("synthetic-a", first_text, user_city="北京", start_new=True)
    assert_saved_turn(agent, "synthetic-a", first, first_text)
    assert first.tool_result['request_kind'] == 'itinerary'
    assert first.tool_result['navigation_requested'] is False
    assert not first.tool_result.get('routes'), 'An itinerary must not pretend to contain verified navigation'
    assert "长沙" in first.message and "2天" in first.message
    assert "当前位置" not in first.message and "出发地**" not in first.message
    second_text = "从北京南站坐高铁到长沙南站，到达后推荐2日游路线"
    second = agent.chat_enhanced("synthetic-a", second_text, first.conversation_id, user_city="北京")
    assert_saved_turn(agent, "synthetic-a", second, second_text, turns=2)
    assert second.tool_result["request_kind"] == "itinerary"
    assert "长沙" in second.message and "2天" in second.message and "当前位置" not in second.message
    assert second.personalization_info["profile_commit"]["status"] == "unchanged"
    task = agent._dialogue_store.load("synthetic-a", second.conversation_id)["task_envelopes"]["travel"]
    assert task["goal"] == second_text
    assert not provider.requests, "Itinerary advice must not invoke navigation or live weather"


@pytest.mark.parametrize("text,origin", [
    ("从长沙南站到橘子洲怎么走", "113.07,28.15"),
    ("在长沙，从火车站到橘子洲怎么走", "113.01,28.19"),
])
def test_remote_route_in_beijing_gps_reaches_real_tool_and_commits(chat, text, origin):
    agent, provider = chat
    result = agent.chat_enhanced("synthetic-a", text, user_city="北京", start_new=True,
        user_location={"source": "browser", "city": "北京", "lng": 116.39, "lat": 39.90})
    assert_saved_turn(agent, "synthetic-a", result, text)
    assert result.tool_result["origin_city"] == result.tool_result["destination_city"] == "长沙市"
    assert result.tool_result["origin_coord"] == dict(zip(("lng", "lat"), map(float, origin.split(","))))
    assert result.personalization_info["profile_commit"]["status"] == "unchanged"
    assert provider.transit()[0]["origin"] == [origin]
    assert provider.transit()[0]["city"] == ["0731"]
    assert "合成提供方线路" in result.message


def test_failed_route_keeps_endpoints_through_feedback_confirmation_and_retry(chat):
    agent, provider = chat
    provider.transit_unavailable = True
    text = '从长沙南站到橘子洲只坐公交'
    first = agent.chat_enhanced('synthetic-a', text, start_new=True)
    assert not first.tool_result['routes']
    before = len(provider.transit())
    feedback = agent.chat_enhanced('synthetic-a', '当前存在上下文丢失', first.conversation_id)
    assert '长沙南站' in feedback.message and '橘子洲' in feedback.message
    assert len(provider.transit()) == before, 'A fault report must not execute the tool'
    provider.transit_unavailable = False
    answer = agent.chat_enhanced('synthetic-a', '是', first.conversation_id)
    assert len(provider.transit()) == before + 1
    assert answer.tool_result['routes'] and '合成提供方线路' in answer.message
    assert 'travel_retry' not in agent._dialogue_store.load('synthetic-a', first.conversation_id)
    assert_saved_turn(agent, 'synthetic-a', answer, '是', turns=3)


def test_retry_failure_can_repeat_without_replacing_original_goal(chat):
    agent, provider = chat
    provider.transit_unavailable = True
    first = agent.chat_enhanced('synthetic-a', '从长沙南站到橘子洲只坐公交', start_new=True)
    cid = first.conversation_id
    for text in ['重试路线查询', '请重试']:
        result = agent.chat_enhanced('synthetic-a', text, cid)
        assert not result.tool_result['routes']
        retry = agent._dialogue_store.load('synthetic-a', cid)['travel_retry']
        assert retry['message'] == '从长沙南站到橘子洲只坐公交'
    agent.chat_enhanced('synthetic-a', '取消', cid)
    assert 'travel_retry' not in agent._dialogue_store.load('synthetic-a', cid)


def test_accounts_concurrently_keep_routes_facts_and_receipts_separate(chat):
    agent, provider = chat
    provider.origin_gate = threading.Barrier(2)
    messages = [("synthetic-a", "我家3人，从长沙南站到橘子洲怎么走"),
                ("synthetic-b", "我家5人，从北京西站到国贸怎么走")]
    def ask(item):
        uid, message = item
        return agent.chat_enhanced(uid, message, user_city="北京", start_new=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(ask, messages))
    provider.origin_gate = None
    assert results[0].conversation_id != results[1].conversation_id
    assert [result.tool_result["origin_city"] for result in results] == ["长沙市", "北京市"]
    reloaded = UserProfileManager(agent.profile_manager.db_path)
    for (uid, message), result, size in zip(messages, results, (3, 5)):
        assert_saved_turn(agent, uid, result, message)
        receipt = result.personalization_info["profile_commit"]
        assert receipt["status"] == "saved" and "family_size" in receipt["updated_fields"]
        assert receipt["revision"]
        assert reloaded.get_profile(uid)["behavior_profile"]["home_energy_usage"]["family_size"] == size
        task = agent._dialogue_store.load(uid, result.conversation_id)["task_envelopes"]["travel"]
        assert task["goal"] == message
        assert not agent._dialogue_store.load("synthetic-b" if uid == "synthetic-a" else "synthetic-a", result.conversation_id)
    before = len(provider.requests)
    with pytest.raises(ConversationOwnershipError):
        agent.chat_enhanced("synthetic-b", "从北京西站到国贸怎么走", results[0].conversation_id)
    assert len(provider.requests) == before


def test_new_session_keeps_profile_but_does_not_inherit_old_trip(chat):
    agent, _ = chat
    old = agent.chat_enhanced("synthetic-a", "我家3人，长沙2日游路线推荐", user_city="北京", start_new=True)
    assert old.personalization_info["profile_commit"]["status"] == "saved"
    message = "从北京西站到国贸怎么走"
    fresh = agent.chat_enhanced("synthetic-a", message, user_city="北京", start_new=True)
    assert fresh.conversation_id != old.conversation_id
    assert_saved_turn(agent, "synthetic-a", fresh, message)
    assert fresh.tool_result["origin_city"] == "北京市"
    assert "长沙" not in fresh.message and "2天" not in fresh.message
    task = agent._dialogue_store.load("synthetic-a", fresh.conversation_id)["task_envelopes"]["travel"]
    assert task["goal"] == message and not task["updates"]
    assert fresh.personalization_info["profile_commit"]["status"] == "unchanged"
    assert agent.profile_manager.get_profile("synthetic-a")["behavior_profile"]["home_energy_usage"]["family_size"] == 3
    assert len(ShortTermMemory(agent.short_term_memory.db_path).get_conversation_history(old.conversation_id)) == 2


def test_contextual_family_correction_reaches_canonical_and_energy_snapshot(chat):
    from agent.energy.household_store import load_profile

    agent, _ = chat
    first = agent.chat_enhanced('synthetic-a', '我家6人，有空调和冰箱，给我家庭节能建议', start_new=True)
    cid = first.conversation_id
    assert agent.profile_manager.get_profile('synthetic-a')['behavior_profile']['home_energy_usage']['family_size'] == 6
    agent.short_term_memory.add_message(
        cid, 'assistant', '目前记录为6人，请告诉我实际有几口人。')
    corrected = agent.chat_enhanced('synthetic-a', '实际五个人', cid)
    profile = agent.profile_manager.get_profile('synthetic-a', refresh=True)
    assert profile['behavior_profile']['home_energy_usage']['family_size'] == 5
    assert profile['basic_info']['family_type'] == '5+'
    assert 'family_size' in corrected.personalization_info['profile_commit']['updated_fields']
    assert load_profile('synthetic-a').family_size == 5
    assert '5人' in corrected.message, corrected.message


def test_family_snapshot_failure_stops_new_plan_after_canonical_commit(chat, monkeypatch):
    import agent.energy.household_store as household_store

    agent, _ = chat
    first = agent.chat_enhanced('synthetic-a', '我家6人，有空调和冰箱，给我家庭节能建议', start_new=True)
    agent.short_term_memory.add_message(
        first.conversation_id, 'assistant', '目前记录为6人，请告诉我实际有几口人。')
    monkeypatch.setattr(household_store, 'save_profile', lambda *_args: False)
    response = agent.chat_enhanced('synthetic-a', '实际五个人', first.conversation_id)
    assert '节能资料同步失败' in response.message
    assert response.tool_result is None
    assert agent.profile_manager.get_profile('synthetic-a', refresh=True)['behavior_profile']['home_energy_usage']['family_size'] == 5


@pytest.mark.parametrize("rate_limited", [False, True])
def test_transit_only_never_recommends_available_driving_at_real_chat_entry(chat, rate_limited):
    agent, provider = chat
    provider.transit_unavailable = True
    provider.transit_rate_limited = rate_limited
    provider.driving_available = True
    message = "从北京西站到国贸，只坐公交"
    result = agent.chat_enhanced("synthetic-a", message, user_city="北京", start_new=True)
    assert_saved_turn(agent, "synthetic-a", result, message)
    assert result.tool_result["routes"] == []
    assert result.tool_result["provider_code"] == ("ROUTE_PROVIDER_RATE_LIMITED" if rate_limited else "MODE_ROUTE_UNAVAILABLE")
    assert "推荐:自驾" not in result.message and "推荐：自驾" not in result.message
    assert "合成提供方驾车路线" not in result.message
    assert result.personalization_info["profile_commit"]["status"] == "unchanged"
