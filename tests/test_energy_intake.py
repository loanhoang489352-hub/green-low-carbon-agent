"""
P17: 节能补数问卷 — 队列计算 / 字段解析 / 路由

覆盖:
1. compute_intake_queue — 空画像/完整画像/部分画像的缺字段与顺序
2. parse_field_answer — 字段级解析(裸值 + 带单位)
3. is_skip_message / ask_question
4. 路由 — intake 进行中把短回答继续当作 energy/update
"""
import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

from agent.energy.models import HouseholdProfile
from agent.energy.intake import (
    compute_intake_queue, parse_field_answer, ask_question, is_skip_message,
    is_unknown_answer,
)
from agent.routing.state_machine import DialogStateMachine


def _empty_profile():
    return HouseholdProfile(
        user_id="u1", family_size=None, home_size_sqm=None, city="", appliances=[],
        monthly_electricity_bill=None, monthly_water_bill=None, monthly_gas_bill=None,
        uses_gas=None, ac_temp_setting=None, shower_minutes=None,
        shower_flow_lpm=None, showers_per_person_week=None, water_price_per_m3=None,
    )


def _full_profile():
    return HouseholdProfile(
        user_id="u2", family_size=3, home_size_sqm=90.0, city="beijing",
        appliances=["空调", "冰箱", "洗衣机"],
        monthly_electricity_bill=200.0, monthly_water_bill=60.0, monthly_gas_bill=80.0,
        uses_gas=True, ac_temp_setting=26, shower_minutes=10,
        shower_flow_lpm=8.0,
        showers_per_person_week=7, water_price_per_m3=5.0,
    )


def test_compute_intake_queue_empty_profile():
    q = compute_intake_queue(_empty_profile())
    # 硬阻断优先,量化增益次之
    assert q[:3] == ["family_size", "appliances", "monthly_electricity_bill"]
    assert "city" in q
    assert "home_size_sqm" in q
    assert "shower_minutes" in q
    # appliances 为空时不追问空调温度(还不知有没有空调)
    assert "ac_temp_setting" not in q


def test_compute_intake_queue_full_profile():
    assert compute_intake_queue(_full_profile()) == []


def test_compute_intake_queue_has_bill_skips_bill_not_city():
    p = _empty_profile()
    p.monthly_electricity_bill = 200.0
    q = compute_intake_queue(p)
    assert "monthly_electricity_bill" not in q
    assert "city" in q  # 城市仍解锁电价,值得追问


def test_compute_intake_queue_known_city_skips_city():
    p = _empty_profile()
    p.city = "beijing"
    q = compute_intake_queue(p)
    assert "city" not in q
    assert "monthly_electricity_bill" in q


def test_parse_field_answer_bare_and_unit():
    assert parse_field_answer("family_size", "3口人") == 3
    assert parse_field_answer("family_size", "三") == 3
    assert parse_field_answer("home_size_sqm", "90平") == 90.0
    assert parse_field_answer("home_size_sqm", "120平方米") == 120.0
    assert parse_field_answer("monthly_electricity_bill", "200元") == 200.0
    assert parse_field_answer("ac_temp_setting", "26度") == 26
    assert parse_field_answer("shower_minutes", "10分钟") == 10.0
    assert parse_field_answer("showers_per_person_week", "7次") == 7.0
    assert parse_field_answer("water_price_per_m3", "5元") == 5.0


def test_parse_field_answer_uses_gas_and_city():
    assert parse_field_answer("uses_gas", "用燃气") is True
    assert parse_field_answer("uses_gas", "不用") is False
    assert parse_field_answer("city", "北京") == "beijing"


def test_parse_field_answer_invalid_returns_none():
    assert parse_field_answer("family_size", "我随便说说") is None
    assert parse_field_answer("home_size_sqm", "不知道") is None
    assert parse_field_answer("ac_temp_setting", "10度") is None  # 低于合理区间
    assert parse_field_answer("shower_minutes", "300分钟") is None  # 超范围


def test_skip_and_ask_question():
    assert is_skip_message("跳过") is True
    assert is_skip_message("够了") is True
    assert is_skip_message("10分钟") is False
    assert "3口人" in ask_question("family_size")


def test_routing_intake_answer_continues_energy():
    sm = DialogStateMachine()
    state = {"active_domain": "energy",
             "energy_intake": {"queue": ["shower_minutes"], "index": 0, "collected": {}}}
    d = sm.handle("10分钟", state, {}, {}, None)
    assert d is not None
    assert d.domain == "energy" and d.act == "update"
    assert d.relation == "continue"


def test_routing_no_intake_returns_none_for_bare_value():
    sm = DialogStateMachine()
    d = sm.handle("10分钟", {"active_domain": "energy"}, {}, {}, None)
    assert d is None


def test_routing_topic_change_breaks_out_of_intake():
    sm = DialogStateMachine()
    state = {"active_domain": "energy",
             "energy_intake": {"queue": ["city"], "index": 0, "collected": {}}}
    d = sm.handle("北京天气怎么样", state, {}, {}, None)
    # 换话题(天气)优先于补数,打断 intake
    assert d is not None and d.act == "explain"


# ===== 2026-10 内测:答"不知道"不该把人卡在同一题上 =====

def test_unknown_answer_detected_but_skip_is_distinct():
    assert is_unknown_answer("不知道") is True
    assert is_unknown_answer("这个我不清楚") is True
    assert is_unknown_answer("没量过") is True
    assert is_unknown_answer("8升") is False
    # 「跳过」是整份问卷都别问了,和"这题答不了"不是一回事
    assert is_unknown_answer("跳过") is False


def test_shower_flow_unknown_parses_to_none():
    """没有流量数据时宁可留空,不能猜一个数出来。"""
    assert parse_field_answer("shower_flow_lpm", "不知道") is None
    assert parse_field_answer("shower_flow_lpm", "8升/分钟") == 8.0


def test_declined_field_leaves_the_queue_for_good():
    p = _full_profile()
    p.shower_flow_lpm = None
    assert "shower_flow_lpm" in compute_intake_queue(p)
    p.declined_intake_fields = ["shower_flow_lpm"]
    assert compute_intake_queue(p) == []


def test_declined_blocker_is_still_asked():
    """人数/电器决定方案能不能生成,答"不知道"也得继续问,不能悄悄跳过。"""
    p = _empty_profile()
    p.declined_intake_fields = ["family_size", "appliances"]
    q = compute_intake_queue(p)
    assert q[:2] == ["family_size", "appliances"]


def test_declined_round_trips_through_profile_dict():
    p = _full_profile()
    p.declined_intake_fields = ["shower_flow_lpm"]
    assert HouseholdProfile.from_dict(p.to_dict()).declined_intake_fields == ["shower_flow_lpm"]
