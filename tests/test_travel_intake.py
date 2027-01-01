"""出行澄清问卷(P18):「我要去南京」这类请求先补齐条件,再出方案。

覆盖三层:
  1. 纯函数层(判定、排队、解析、写回);
  2. 会话流程层(真实 chat_enhanced 走一遍多轮澄清,只替换外部服务);
  3. 边界层(跳过、反问句、点到点导航不受影响)。
"""
from contextlib import closing
import json
import sqlite3
import threading
import urllib.parse
import urllib.request

import pytest

import paths
from agent.core import GreenAgent
from agent.conversation_store import ConversationStore
from agent.energy import delegation, household_store
from agent.intent import IntentRecognizer
from agent.routing import DialogueStateStore
from agent.travel import intake
from agent.travel.request import parse_travel_request
from memory import working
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
    """Only provider I/O is replaced; real parsers still run."""

    def __init__(self):
        self.requests = []
        self.guard = threading.Lock()
        self.places = {
            ("北京南站", None): ("116.32,39.89", "北京市", "010"),
            ("南京南站", None): ("118.79,32.06", "南京市", "025"),
            ("中山陵", "南京"): ("118.85,32.06", "南京市", "025"),
        }
        self.hotels = [
            {"id": "h1", "name": "合成酒店(南京站店)", "location": "118.80,32.05",
             "address": "合成路1号", "cityname": "南京市", "adcode": "025000",
             "type": "商务住宅;宾馆酒店"},
        ]

    def open(self, request, **kwargs):
        url = getattr(request, "full_url", request)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        with self.guard:
            self.requests.append((url, query))
        if "restapi.amap.com/v3/place/text" in url:
            keywords = query.get("keywords", [""])[0]
            if "酒店" in keywords:
                return JsonResponse({"status": "1", "pois": self.hotels})
            name = query.get("keywords", [""])[0]
            city = query.get("city", [None])[0]
            place = self.places.get((name, city))
            pois = [] if not place else [{
                "id": "p1", "name": name, "location": place[0], "address": "合成地址",
                "cityname": place[1], "adcode": place[2], "type": "风景名胜",
            }]
            return JsonResponse({"status": "1", "pois": pois})
        if "restapi.amap.com/v3/geocode/geo" in url:
            address = query["address"][0]
            city = query.get("city", [None])[0]
            place = self.places.get((address, city))
            return JsonResponse({"status": "1", "geocodes": [] if not place else [{
                "location": place[0], "city": place[1], "citycode": place[2],
            }]})
        if "restapi.amap.com/v3/direction/transit/integrated" in url:
            return JsonResponse({"status": "1", "route": {"transits": [{
                "duration": "3600", "distance": "100000", "cost": "553", "segments": [{"bus": {"buslines": [{
                    "name": "合成高铁", "distance": "100000", "type": "铁路",
                    "departure_stop": {"name": "合成起点站"},
                    "arrival_stop": {"name": "合成终点站"},
                    "polyline": "116.32,39.89;118.79,32.06",
                }]}}],
            }]}})
        if "restapi.amap.com/v4/direction/bicycling" in url:
            return JsonResponse({"errcode": 0, "data": {"paths": []}})
        if "restapi.amap.com/v3/direction/driving" in url:
            return JsonResponse({"status": "1", "route": {"paths": []}})
        if "restapi.amap.com/v3/direction/walking" in url:
            return JsonResponse({"status": "1", "route": {"paths": []}})
        return JsonResponse({"status": "1"})


class StubResponseGenerator:
    """只替换最后成文那一步(等价于 LLM 不可用时的本地模板)。

    之前夹具里没有它,于是「问卷进行中插一句别的问题」这条路径根本没被测到 ——
    提问被当成槽位答案的 bug 正是从这条缝里漏过去的。
    """

    def generate_response(self, user_input, context=None, **kwargs):
        return {"message": f"【模板回复】{user_input}", "suggestions": [],
                "knowledge_refs": [], "response_type": "template"}


@pytest.fixture
def chat(tmp_path, monkeypatch):
    for key, value in {
        "DATA_DIR": tmp_path, "USER_PROFILES_DB": tmp_path / "profiles.db",
        "SHORT_TERM_DB": tmp_path / "short.db", "LONG_TERM_MEMORY_DB": tmp_path / "long.db",
        "HOUSEHOLDS_DB": tmp_path / "households.db", "ACCOUNTS_DB": tmp_path / "accounts.db",
    }.items():
        monkeypatch.setattr(paths, key, value)
    monkeypatch.setattr(household_store, "HOUSEHOLDS_DB", paths.HOUSEHOLDS_DB)
    monkeypatch.setattr(delegation, "HOUSEHOLDS_DB", paths.HOUSEHOLDS_DB)
    monkeypatch.setattr(working, "WORKSPACE_SNAPSHOT_DIR", tmp_path / "working")
    monkeypatch.setattr(working, "_working_memory_instance", None)
    monkeypatch.setattr(ConversationStore, "_instance", None)
    monkeypatch.setattr(LongTermMemory, "_compute_embedding_blob", lambda *a: None)
    for key, value in {"UNDERSTANDING_MODE": "rules", "JEV_ROUTING_MODE": "off", "LLM_MOCK": "true",
                       "USE_LANGGRAPH": "false", "USE_REACT": "false",
                       "GAODE_API_KEY": "synthetic-provider-key"}.items():
        monkeypatch.setenv(key, value)
    with closing(sqlite3.connect(paths.HOUSEHOLDS_DB)) as db:
        db.execute("CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY,profile_json TEXT NOT NULL,delegation_level INTEGER DEFAULT 1,updated_at TEXT NOT NULL)")
        db.execute("CREATE TABLE household_plans(plan_id TEXT PRIMARY KEY,user_id TEXT,plan_json TEXT,status TEXT)")
        db.commit()
    agent = GreenAgent.__new__(GreenAgent)
    agent.use_llm = False
    agent.use_langgraph = False
    agent.langgraph_agent = None
    agent.rag_enabled = False
    agent.rag_engine = None
    agent.intent_recognizer = IntentRecognizer()
    agent.profile_manager = UserProfileManager(paths.USER_PROFILES_DB)
    agent.dynamic_updater = DynamicProfileUpdater(paths.USER_PROFILES_DB)
    agent.short_term_memory = ShortTermMemory(paths.SHORT_TERM_DB)
    agent.long_term_memory = LongTermMemory(paths.LONG_TERM_MEMORY_DB)
    agent._dialogue_store = DialogueStateStore(tmp_path / "dialogue.db")
    agent.conversation_store = ConversationStore()
    agent.active_conversations = agent.conversation_store._conversations
    agent.user_conversations = agent.conversation_store._user_index
    agent.response_generator = StubResponseGenerator()
    agent.profile_manager.create_profile("synthetic-a")
    provider = SyntheticProvider()
    monkeypatch.setattr(urllib.request, "urlopen", provider.open)
    yield agent, provider
    from db.connection import close_all
    close_all()


# ---------------------------------------------------------------------------
# 1. 纯函数层
# ---------------------------------------------------------------------------
def test_city_destination_without_duration_enters_the_intake():
    request = parse_travel_request("我要去南京旅游").as_dict()
    assert intake.is_trip_request(request, "我要去南京旅游") is True
    assert intake.compute_queue(request) == ["days", "trip_date", "origin", "lodging"]


def test_point_to_point_navigation_never_enters_the_intake():
    request = parse_travel_request("从北京南站到南京南站怎么走").as_dict()
    assert intake.is_trip_request(request, "从北京南站到南京南站怎么走") is False
    place = parse_travel_request("我要去万家灯火大厦").as_dict()
    assert intake.is_trip_request(place, "我要去万家灯火大厦") is False


def test_queue_skips_slots_that_are_already_known():
    request = parse_travel_request("南京2日游").as_dict()
    assert request["days"] == 2
    assert intake.compute_queue(request) == ["trip_date", "origin", "lodging"]
    assert intake.compute_queue(request, collected={"origin": {"origin": "北京南站"}}) == ["trip_date", "lodging"]


def test_parse_answer_reads_several_slots_from_one_reply():
    values = intake.parse_answer("后天从北京南站出发，待2天，住新街口附近",
                                 ["days", "trip_date", "origin", "lodging"])
    assert values["days"] == 2
    assert values["origin"] == "北京南站"
    assert values["origin_kind"] == "place"
    assert values["accommodation_request"]
    assert values["trip_date"]


def test_full_sentence_answer_carries_the_origin_clause():
    from agent.travel.intake import parse_origin, parse_answer

    assert parse_origin("从北京南站出发去长沙玩两天") == ("北京南站", "place")
    values = parse_answer("后天从北京南站出发去长沙玩两天，住新街口附近",
                          ["trip_date", "origin", "days", "lodging"])
    assert values.get("origin") == "北京南站"
    assert values.get("days") == 2
    assert values.get("trip_date")
    assert values.get("accommodation_request")


def test_preference_words_are_not_read_as_an_origin():
    from agent.travel.intake import parse_origin

    assert parse_origin("我偏好安静的地方") is None
    assert parse_origin("推荐玩法我想要慢一点") is None


def test_parse_answer_refuses_to_guess():
    assert intake.parse_answer("呃……到时候再说吧", ["days", "trip_date"]) == {}


def test_relative_day_counters_are_dates_not_durations():
    from datetime import datetime, timedelta, timezone
    today = datetime.now(timezone(timedelta(hours=8))).date()
    values = intake.parse_answer("三天后从北京南站出发", ["days", "trip_date", "origin"])
    assert values["trip_date"] == (today + timedelta(days=3)).isoformat()
    assert "days" not in values, "「三天后」是日期,不是行程天数"
    assert values["origin"] == "北京南站"


def test_lodging_answers_map_to_scope_or_candidates():
    assert intake.parse_lodging("当天往返")[0] == "round_trip"
    assert intake.parse_lodging("过夜")[0] == "overnight"
    assert intake.parse_lodging("你帮我挑几个")[1] == "recommend"
    area = intake.parse_lodging("住新街口附近", allow_area=True)[1]
    assert area and "新街口" in area


def test_current_location_is_an_accepted_origin():
    origin, kind = intake.parse_origin("当前位置")
    assert origin == "当前位置" and kind == "current"


def test_skip_and_question_detection():
    assert intake.is_skip_message("跳过，直接给方案") is True
    assert intake.is_intake_question("这趟要待几天呢？") is True
    assert intake.is_intake_question("2天") is False


def test_apply_values_writes_slots_into_the_travel_task_only():
    task = {"request_state": {"schema_version": 1, "kind": "route", "destination": "南京",
                              "city": "南京", "sources": {}}}
    updated = intake.apply_values(task, {"days": 2, "trip_date": "2026-11-22",
                                         "origin": "北京南站", "origin_kind": "place",
                                         "trip_scope": "round_trip"},
                                  request={"city": "南京", "destination": "南京"})
    state = updated["request_state"]
    assert state["kind"] == "itinerary"
    assert state["days"] == 2 and state["trip_date"] == "2026-11-22"
    assert state["origin"] == "北京南站"
    assert state["sources"]["days"]["source"] == "user_request"
    model = updated["itinerary"]
    assert model["duration_days"] == 2
    assert model["origin"] == "北京南站"
    assert model["base_city"] == "南京"
    summary = intake.confirmed_summary(updated)
    assert "出发日期 2026-11-22" in summary and "当天往返" in summary


# ---------------------------------------------------------------------------
# 2. 会话流程层(真实 chat_enhanced)
# ---------------------------------------------------------------------------
def test_bare_city_request_asks_one_question_per_turn(chat):
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    assert first.tool_result is None, "澄清轮不得直接出方案"
    assert "待几天" in first.message
    assert first.personalization_info.get("travel_intake_active") is True
    assert not provider.requests, "澄清轮不得调用外部服务"

    second = agent.chat_enhanced("synthetic-a", "2天", first.conversation_id, user_city="北京")
    assert second.tool_result is None
    assert "哪天出发" in second.message

    third = agent.chat_enhanced("synthetic-a", "后天从北京南站出发", second.conversation_id,
                                user_city="北京")
    assert third.tool_result is None
    assert "住宿" in third.message

    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    request_state = state["task_envelopes"]["travel"]["request_state"]
    assert request_state["days"] == 2
    assert request_state["origin"] == "北京南站"
    assert request_state["trip_date"]


def test_skip_ends_the_intake_and_the_plan_is_produced(chat):
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    assert first.tool_result is None
    second = agent.chat_enhanced("synthetic-a", "跳过，直接给方案", first.conversation_id,
                                 user_city="北京")
    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    assert "travel_intake" not in state, "跳过必须结束问卷"
    assert second.intent == "travel_planning"
    assert second.tool_result is not None
    assert second.tool_result.get("request_kind") == "itinerary"


def test_clarification_answers_never_reach_the_permanent_profile(chat):
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    agent.chat_enhanced("synthetic-a", "2天，从北京南站出发", first.conversation_id, user_city="北京")
    profile = agent.profile_manager.get_profile("synthetic-a")
    blob = json.dumps(profile, ensure_ascii=False)
    assert "北京南站" not in blob, "澄清答案只属于本次会话,不得写入长期画像"


def test_accommodation_request_is_answered_by_a_tool_not_by_a_guess(chat):
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    agent.chat_enhanced("synthetic-a", "2天", first.conversation_id, user_city="北京")
    agent.chat_enhanced("synthetic-a", "明天从北京南站出发", first.conversation_id, user_city="北京")
    last = agent.chat_enhanced("synthetic-a", "你帮我挑几个候选", first.conversation_id, user_city="北京")
    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    request_state = state["task_envelopes"]["travel"]["request_state"]
    assert request_state["accommodation_request"] == "recommend"
    hotels = (state["task_envelopes"]["travel"].get("itinerary") or {}).get("journey", {}).get("hotels")
    if hotels is not None:
        assert all(hotel.get("name") for hotel in hotels)
        assert "价格" in last.message or "需自行确认" in last.message


def test_places_the_map_could_not_resolve_are_named_in_the_plan():
    from agent.travel.handler import unverified_places_block

    journey = {"days": [{"day": 1, "city": "南京", "requested_places": ["中山陵", "万家灯火大厦"],
                         "unresolved_places": [
                             {"name": "万家灯火大厦", "status": "unmatched", "place_index": 2,
                              "candidate_alternatives": []}]}]}
    block = unverified_places_block(journey)
    assert "未核验的地点" in block
    assert "万家灯火大厦" in block
    assert "没有检索到" in block
    assert "我不替你猜" in block, "地点没查到时要给用户一个可执行的下一步"


def test_ambiguous_place_is_reported_as_ambiguous_not_unmatched():
    from agent.travel.handler import unverified_places_block

    journey = {"days": [{"day": 1, "city": "南京",
                         "unresolved_places": [
                             {"name": "明孝陵景区", "status": "ambiguous", "place_index": 2,
                              "candidate_alternatives": [{"id": "a"}, {"id": "b"}]}]}]}
    block = unverified_places_block(journey)
    assert "2个同名候选" in block
    assert "没有检索到" not in block


def test_verified_journey_has_no_unverified_block():
    from agent.travel.handler import unverified_places_block

    assert unverified_places_block({"days": [{"day": 1, "city": "南京", "unresolved_places": []}]}) == ""
    assert unverified_places_block({}) == ""


def test_hotel_lookup_returns_only_verified_name_and_address():
    from agent.travel import journey

    class StubBudget:
        def __init__(self, payload):
            self.payload = payload
            self.calls = []

        def request(self, path, parameters):
            self.calls.append((path, parameters))
            return self.payload

    payload = {"status": "1", "pois": [
        {"id": "h1", "name": "合成酒店(南京站店)", "location": "118.80,32.05",
         "address": "合成路1号", "cityname": "南京市", "adcode": "320100", "type": "宾馆酒店"},
        {"id": "x1", "name": "南京站", "location": "118.79,32.06",
         "address": "合成路2号", "cityname": "南京市", "adcode": "320100", "type": "火车站"},
    ]}
    budget = StubBudget(payload)
    hotels = journey.lookup_hotels("南京", "provider-key", budget)
    assert [hotel["name"] for hotel in hotels] == ["合成酒店(南京站店)"]
    assert hotels[0]["address"] == "合成路1号"
    assert hotels[0]["status"] == "verified"
    assert budget.calls[0][0] == "/v3/place/text"
    assert budget.calls[0][1]["city"] == "南京"


def test_unparseable_answers_stop_after_three_attempts(chat):
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    assert first.tool_result is None
    for _ in range(intake.MAX_INTAKE_ATTEMPTS - 1):
        reply = agent.chat_enhanced("synthetic-a", "呃……回头再说", first.conversation_id,
                                    user_city="北京")
        assert reply.tool_result is None
    last = agent.chat_enhanced("synthetic-a", "呃……回头再说", first.conversation_id, user_city="北京")
    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    assert "travel_intake" not in state, "连续答不上来必须停止追问"
    assert last.tool_result is not None


def test_known_duration_only_skips_the_days_question(chat):
    agent, provider = chat
    result = agent.chat_enhanced("synthetic-a", "长沙2日游路线推荐", user_city="北京", start_new=True)
    assert result.tool_result is None, "天数已知仍需确认出发日期等缺项"
    assert result.personalization_info['travel_intake_queue'][0] == 'trip_date'
    assert 'days' not in result.personalization_info['travel_intake_queue']
    skipped = agent.chat_enhanced('synthetic-a', '跳过，直接给方案', result.conversation_id, user_city='北京')
    assert skipped.tool_result is not None
    assert skipped.tool_result['request_kind'] == 'itinerary'


def test_conditions_stated_in_the_first_sentence_are_recorded_not_assumed(chat):
    agent, provider = chat
    result = agent.chat_enhanced("synthetic-a", "后天从北京南站出发去长沙玩两天，住新街口附近",
                                 user_city="北京", start_new=True)
    assert result.personalization_info['travel_intake_queue'] == ['trip_style']
    assert not result.personalization_info['offer_budget']
    result = agent.chat_enhanced('synthetic-a', '我选自由组合', result.conversation_id, user_city='北京')
    assert result.tool_result is not None
    state = agent._dialogue_store.load("synthetic-a", result.conversation_id)
    request_state = state["task_envelopes"]["travel"]["request_state"]
    assert request_state["origin"] == "北京南站"
    assert request_state["trip_date"]
    assert request_state["accommodation_request"]
    assert request_state["sources"]["origin"]["source"] == "user_request"


def test_point_to_point_route_is_not_interrupted(chat):
    agent, provider = chat
    result = agent.chat_enhanced("synthetic-a", "从北京南站到南京南站怎么走", user_city="北京",
                                 start_new=True)
    assert result.tool_result is not None
    assert result.tool_result.get("request_kind") != "itinerary"


# ---------------------------------------------------------------------------
# 3. 上下文与意图:问卷进行中的回答不能被别的意图抢走(2026-11-20 线上会话复盘)
# ---------------------------------------------------------------------------
def test_current_location_answer_is_not_stolen_by_the_location_intent(chat):
    """「当前位置」是出发地槽位的答案,不是位置查询。

    线上会话里用户回「当前位置」,规则把它判成 location_query,问卷被打断,
    行程再也没出方案,用户看到的只是一条定位信息。
    """
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    assert "待几天" in first.message
    second = agent.chat_enhanced("synthetic-a", "一天", first.conversation_id, user_city="北京")
    assert "哪天出发" in second.message
    third = agent.chat_enhanced("synthetic-a", "明天", second.conversation_id, user_city="北京")
    assert "从哪里出发" in third.message

    fourth = agent.chat_enhanced("synthetic-a", "当前位置", third.conversation_id, user_city="北京")
    assert fourth.intent == "travel_planning", "问卷中的回答不该被判成位置查询"
    assert "lodging" not in (fourth.personalization_info.get("travel_intake_queue") or [])
    assert fourth.tool_result["request_kind"] == "itinerary", "无过夜需求的一日游应继续收集景点"
    assert "浏览器定位显示" not in fourth.message

    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    request_state = state["task_envelopes"]["travel"]["request_state"]
    assert request_state["origin"] == "当前位置"
    assert request_state["origin_kind"] == "current"
    assert request_state["days"] == 1


def test_a_side_question_does_not_orphan_the_intake(chat):
    """插一句别的问题(「我在哪」)不能把问卷变成孤儿。"""
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    agent.chat_enhanced("synthetic-a", "一天", first.conversation_id, user_city="北京")
    side = agent.chat_enhanced("synthetic-a", "我在哪", first.conversation_id, user_city="北京")
    assert side.intent == "location_query"
    assert "接着刚才的问题" in side.message, "答完别的问题要把行程接回来"

    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    assert state["travel_intake"]["queue"], "插话之后问卷不能丢"
    assert state["active_domain"] == "travel", "问卷进行中不能把活跃域清掉"

    nxt = agent.chat_enhanced("synthetic-a", "明天", first.conversation_id, user_city="北京")
    assert "从哪里出发" in nxt.message, "下一句仍然接得上问卷"


def test_router_keeps_a_pending_intake_answer_out_of_the_location_branch():
    from agent.intent import IntentRecognizer
    from agent.routing.router import Router

    state = {"active_domain": "travel",
             "travel_intake": {"queue": ["origin", "lodging"], "collected": {}}}
    demand = Router(IntentRecognizer()).understand("当前位置", state)
    assert demand.intent == "travel_planning" and demand.domain == "travel"


def test_interrupt_keeps_the_travel_intake_reachable():
    from agent.routing.demand import Demand, advance_state

    state = {"active_domain": "travel",
             "travel_intake": {"queue": ["origin"], "collected": {}}}
    state = advance_state(state, Demand(domain="general", act="explain", intent="location_query",
                                        relation="interrupt", message="我在哪"), "我在哪")
    assert state["active_domain"] == "travel"
    assert state["travel_intake"]["queue"] == ["origin"]


# ---------------------------------------------------------------------------
# 4. 槽位语义(2026-11-20 21:02 线上会话复盘)
#    声明式槽位规格:裸值只落当前槽位、类型不合规不写、问题编号固定、
#    没接住时给候选、问卷答案不进长期记忆。
# ---------------------------------------------------------------------------
def test_bare_one_is_the_duration_not_the_origin():
    values = intake.parse_answer("1", ["days", "trip_date", "origin", "lodging"],
                                 {"city": "南京"}, current="days")
    assert values.get("days") == 1
    assert "origin" not in values, "裸值只落当前槽位:问天数时「1」不是出发地"


def test_bare_one_is_not_an_origin_even_when_the_origin_is_asked():
    values = intake.parse_answer("1", ["days", "trip_date", "origin", "lodging"],
                                 {"city": "南京"}, current="origin")
    assert "origin" not in values
    assert "days" not in values


def test_apply_values_refuses_a_non_place_origin():
    task = {"request_state": {"schema_version": 1, "kind": "route", "destination": "南京",
                              "city": "南京", "sources": {}}}
    updated = intake.apply_values(task, {"origin": "1", "origin_kind": "place"},
                                  request={"city": "南京", "destination": "南京"})
    state = updated["request_state"]
    assert "origin" not in state
    assert "origin" not in (state.get("sources") or {})


def test_lodging_accepts_the_users_own_words():
    assert intake.parse_answer("你帮我候选", ["lodging"], {}, current="lodging")[
        "accommodation_request"] == "recommend"
    assert intake.parse_answer("帮我挑几个", ["lodging"], {}, current="lodging")[
        "accommodation_request"] == "recommend"
    assert intake.parse_answer("当天往返", ["lodging"], {}, current="lodging")[
        "trip_scope"] == "round_trip"


def test_question_number_follows_the_slot_not_the_remaining_count():
    assert "这是第 1 个问题" in intake.ask_question("days", {"city": "南京"})
    assert "这是第 3 个问题" in intake.ask_question("origin", {"city": "南京"})
    assert intake.ask_question("origin", {"city": "南京"}, remaining=1) == \
        intake.ask_question("origin", {"city": "南京"}, remaining=4)


def test_disambiguation_offers_options_instead_of_repeating_the_question():
    text = intake.disambiguation_question("days", {"city": "南京"})
    assert "选一个就行" in text
    assert "1 天" in text and "2 天" in text
    assert "跳过" in text


def test_the_dialogue_act_is_written_while_the_intake_is_open(chat):
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    act = state.get("dialogue_act") or {}
    assert act.get("kind") == "slot_filling"
    assert act.get("domain") == "travel"
    assert act.get("slot") == "days"
    assert act.get("question_no") == 1

    agent.chat_enhanced("synthetic-a", "2天", first.conversation_id, user_city="北京")
    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    assert (state.get("dialogue_act") or {}).get("slot") == "trip_date"


def test_bare_one_advances_the_intake_and_never_writes_a_dirty_origin(chat):
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    assert "待几天" in first.message
    second = agent.chat_enhanced("synthetic-a", "1", first.conversation_id, user_city="北京")
    assert "哪天出发" in second.message, "「1」应当被当作天数"
    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    request_state = state["task_envelopes"]["travel"]["request_state"]
    assert request_state["days"] == 1
    assert request_state.get("origin") != "1"


def test_the_2102_session_reaches_a_plan_without_a_dirty_origin(chat):
    """复跑 21:02 线上会话的六轮:我要去南京 → 1 → 1 → 1天 → 明天 → 你帮我候选。

    以前这一轮把「1」写成了出发地,出发地这一项根本没问,会话停在第 6 轮没出方案。
    """
    agent, provider = chat
    conversation_id = None
    replies = []
    for text in ["我要去南京旅游", "1", "1", "1天", "明天", "你帮我候选"]:
        response = agent.chat_enhanced("synthetic-a", text, conversation_id, user_city="北京",
                                       start_new=conversation_id is None)
        conversation_id = response.conversation_id
        replies.append(response)
    state = agent._dialogue_store.load("synthetic-a", conversation_id)
    request_state = state["task_envelopes"]["travel"]["request_state"]
    assert request_state["days"] == 1
    assert request_state["trip_date"]
    assert request_state["accommodation_request"] == "recommend"
    assert request_state.get("origin") != "1", "「1」绝不能被写成出发地"
    assert "从哪里出发" in "".join(r.message for r in replies), "出发地这一项必须被问到"

    final = agent.chat_enhanced("synthetic-a", "北京南站", conversation_id, user_city="北京")
    assert final.tool_result is not None, "补齐后必须出方案"
    state = agent._dialogue_store.load("synthetic-a", conversation_id)
    request_state = state["task_envelopes"]["travel"]["request_state"]
    assert request_state["origin"] == "北京南站"


def test_energy_intake_survives_an_interruption():
    """插话之后节能问卷只是「暂停」,不是死掉:用户回来回答仍然接得上。"""
    from agent.intent import IntentRecognizer
    from agent.routing.router import Router

    state = {"active_domain": "energy",
             "energy_intake": {"queue": ["family_size"], "index": 0, "collected": {}},
             "intake_paused": True,
             "dialogue_act": {"kind": "slot_filling", "domain": "energy", "slot": "family_size",
                              "question_no": 1, "attempts": 0, "asked_at": None,
                              "queue": ["family_size"]}}
    demand = Router(IntentRecognizer()).understand("3口人", state)
    assert demand.domain == "energy" and demand.act == "update"


def test_intake_answers_never_reach_long_term_memory():
    """问卷答案是本轮答案,不是长期事实(巩固流程必须跳过)。"""
    from memory.consolidation import MemoryConsolidator, ThresholdStrategy

    consolidator = MemoryConsolidator.__new__(MemoryConsolidator)
    consolidator.strategy = ThresholdStrategy()
    messages = [
        {"role": "assistant", "content": "这次打算在南京待几天？（例如 2 或 2天）；这是第 1 个问题"},
        {"role": "user", "content": "从北京南站出发，待2天"},
        {"role": "assistant", "content": "好，出发地我记下了。下一项：\n\n住宿怎么安排？"},
    ]
    important = consolidator._extract_important_memories(messages)
    assert all("北京南站" not in item["content"] for item in important), \
        "问卷答案不得被巩固成长期记忆"


def test_a_new_destination_starts_another_trip_instead_of_filling_the_slot(chat):
    """问卷进行中改目的地 = 新的一趟行程,不是问卷答案。"""
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    assert "待几天" in first.message
    second = agent.chat_enhanced("synthetic-a", "我要去上海", first.conversation_id, user_city="北京")
    state = agent._dialogue_store.load("synthetic-a", first.conversation_id)
    assert "travel_intake" not in state, "改目的地后旧问卷作废"
    assert "没接住" not in second.message


def test_restating_a_known_condition_is_not_a_miss(chat):
    """再说一次已经记下的条件(「1天」)不该掉进「没接住」的循环。"""
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    second = agent.chat_enhanced("synthetic-a", "1", first.conversation_id, user_city="北京")
    assert "哪天出发" in second.message
    third = agent.chat_enhanced("synthetic-a", "1天", second.conversation_id, user_city="北京")
    assert "没接住" not in third.message, "已经记下的条件被重说时不该当成没接住"
    assert "哪天出发" in third.message, "当前这一项仍然要问"


def test_a_weather_question_is_not_a_departure_date(chat):
    """问天气不是回答:「明天」不能被写成出发日期(2026-11-21 线上复现)。"""
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    second = agent.chat_enhanced("synthetic-a", "2天", first.conversation_id, user_city="北京")
    assert "哪天出发" in second.message
    third = agent.chat_enhanced("synthetic-a", "南京明天天气怎么样", second.conversation_id, user_city="北京")
    state = agent._dialogue_store.load("synthetic-a", second.conversation_id)
    collected = (state.get("travel_intake") or {}).get("collected") or {}
    assert "trip_date" not in collected, "提问里的日期被写成了已确认的出发日期"
    assert "哪天出发" in third.message, "插话之后要把这一项重新问一遍"


def test_a_question_is_not_a_place(chat):
    """「我从哪走比较好呢」是提问,不是出发地。"""
    agent, provider = chat
    first = agent.chat_enhanced("synthetic-a", "我要去南京旅游", user_city="北京", start_new=True)
    second = agent.chat_enhanced("synthetic-a", "2天", first.conversation_id, user_city="北京")
    agent.chat_enhanced("synthetic-a", "我从哪走比较好呢", second.conversation_id, user_city="北京")
    state = agent._dialogue_store.load("synthetic-a", second.conversation_id)
    collected = (state.get("travel_intake") or {}).get("collected") or {}
    assert "origin" not in collected, "提问被当成了出发地"
    origin = ((state.get("task_envelopes") or {}).get("travel") or {}).get("request_state") or {}
    assert origin.get("origin") in (None, ""), "提问被写进了任务信封的出发地"


def test_a_question_clause_never_fills_a_slot():
    """单元级:句子里的问句片段不落槽位,纯答案照旧。"""
    from agent.slots import is_question, parse_slots
    from agent.travel.intake import TRAVEL_SLOTS, parse_answer

    assert is_question("南京明天天气怎么样")
    assert is_question("我从哪走比较好呢")
    assert not is_question("2天")
    assert not is_question("明天")
    assert not is_question("南京南站")

    specs = TRAVEL_SLOTS.specs()
    assert parse_slots("南京明天天气怎么样", specs, current="trip_date") == {}
    assert parse_slots("明天", specs, current="trip_date").get("trip_date")
    assert "origin" not in parse_answer("我从哪走比较好呢")
