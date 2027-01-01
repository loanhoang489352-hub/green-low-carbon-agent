"""Offline, synthetic tests for the standalone travel report. No account or map service."""
from datetime import datetime, timedelta
import pytest

from agent.travel_reporter import TravelHTMLReporter


GATES = {"gates_passed": True, "gates": dict.fromkeys((
    "G1_evidence_integrity", "G2_weather_and_scope_safety", "G3_carbon_boundary_honesty",
    "G4_privacy_and_ownership", "G5_ranking_consistency", "G6_delivery_completeness",
), True)}
BELIEF = {"active_exclusions": {"cycling": {"evidence_span": "private_reason"}},
          "effective_weights": dict(cost=.55, carbon=.15, effort=.15, comfort=.15)}


def plan():
    meta = dict(type="公交", carbon_unit="kgCO2/人次", carbon_boundary="test",
                carbon_factor_source="synthetic", carbon_factor_version="v1")
    routes = [
        dict(meta, line="甲线", duration_min=12, cost_yuan=8, carbon_kg=.8, choice_id="a"),
        dict(meta, line="乙线", duration_min=36, cost_yuan=2, carbon_kg=.2, choice_id="b",
             steps=["乘乙线", "步行至东门"]),
        dict(type="骑行", line="excluded-route"),
        dict(type="其它", line="ineligible-route", recommendation_eligible=False),
    ]
    return dict(origin="甲站", destination="乙站", routes=routes, confirmed_choice_id="b",
                recommended=routes[1], travel_stage="confirmed", route_scope="local")


def render(data, *, gates=GATES, stage="行动"):
    scaffold = {"stage": stage, "if_then_plan": {
        "cue": "出发前", "action": "核对站点，按原方案走\nBEGIN:VEVENT", "fallback": "临时再查班次"}}
    html, audit = TravelHTMLReporter().render_travel_plan(
        tool_result=data, harness_report=gates, belief_summary=BELIEF, behavior_scaffold=scaffold)
    assert audit["passed"] and audit["has_csp_meta"]
    return html


def test_confirmed_route_identity_eligibility_and_privacy():
    html = render(plan())
    hero = html.split("</section>", 1)[0]
    assert "乙线" in hero and "甲线" not in hero and "36 分钟" in hero
    assert "private_reason" not in html and "excluded-route" not in html and "ineligible-route" not in html
    assert "北京绿色生活季" not in html and "乘乙线" in html and "6/6 门禁全过" in html
    assert 'id="w-cost" type="range" min="0" max="100" value="55"' in html


def test_untrusted_route_and_ambiguous_choice():
    data = plan()
    del data["confirmed_choice_id"]
    data["recommended"] = {"type": "公交"}
    data["routes"][0]["line"] = "</script><script>window.BAD=1</script>"
    html = render(data)
    assert html.count("<script>") == 1 and "无法唯一匹配" in html
    assert 'id="btn-export-ics"' not in html


@pytest.mark.parametrize("gates", [
    None, dict(GATES, gates_passed=False),
    dict(GATES, gates={**GATES["gates"], "G2_weather_and_scope_safety": "false"}),
    dict(GATES, gates={"G4_short_trip_walk": True}),
])
def test_missing_or_bad_verification_cannot_export(gates):
    html = render(plan(), gates=gates)
    assert 'id="btn-export-ics"' not in html and "6/6 门禁全过" not in html and "先回到对话复核" in html


def test_door_before_days():
    arrival = dict(plan(), status="verified", access=dict(line="接驳甲线"))
    data = dict(request_kind="itinerary", itinerary=dict(base_city="合成城", arrival_plan=arrival,
        days=[dict(day=1, city="合成城", places=[dict(name="合成公园", status="verified")])]))
    html = render(data)
    assert html.index("先到目的地") < html.index("乘乙线") < html.index("接驳甲线") < html.index("合成公园")
    assert "excluded-route" not in html and "ineligible-route" not in html
    arrival["status"] = "unavailable"
    assert "接驳甲线" not in render(data)


def test_day_legs_do_not_compete_with_whole_trips():
    data = dict(request_kind="itinerary", itinerary=dict(
        base_city="合成城", days=[dict(day=1, city="合成城",
        places=[dict(name="公园", status="verified"), dict(name="unverified_point")],
        legs=[dict(routes=[dict(type="isolated_leg")])])],
        strategies=[dict(title="少换乘组合", description="已核实 1 段", steps=["先乘车"])]))
    html = render(data)
    assert "少换乘组合" in html and "公园" in html and "先乘车" in html
    assert "unverified_point" not in html and "isolated_leg" not in html and 'id="w-cost"' not in html


@pytest.fixture(scope="module")
def edge():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        yield browser
        browser.close()


@pytest.mark.parametrize("width", [1440, 1280, 390, 360])
def test_offline_edge(edge, width, tmp_path):
    pg = edge.new_page(viewport={"width": width, "height": 850}, offline=True)
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("request", lambda r: errors.append(r.url))
    try:
        pg.set_content(render(plan()))
        assert pg.locator(".route-row").count() == 2
        assert pg.locator("#w-cost").input_value() == "55"
        pg.keyboard.press("Tab")
        assert pg.locator("nav a").first.evaluate("a => document.activeElement === a")
        pg.keyboard.press("Enter")
        assert pg.locator("#actions").evaluate("e=>document.activeElement===e")
        pg.locator('[data-focus="time"]').click()
        assert "少24 分钟" in pg.locator("#comparison").inner_text()
        assert "乙线" in pg.locator(".ticket").inner_text()
        pg.locator('[data-focus="cost"]').click()
        assert "乙线" in pg.locator(".route-row").first.inner_text()
        pg.locator('[data-focus="reset"]').click()
        assert "甲线" in pg.locator(".route-row").first.inner_text()
        assert pg.locator("button").evaluate_all("a=>a.every(b=>b.getBoundingClientRect().height>=44)")
        pg.locator("#btn-export-ics").click()
        assert "未来" in pg.locator("#status").inner_text()
        for btn in pg.locator("[data-b]").all():
            btn.click()
            assert btn.get_attribute("aria-pressed") == "true"
            assert pg.locator("#ifthen-fallback").inner_text() == pg.locator("#barrier-result").inner_text()
        pg.locator('[data-b="luggage"]').click()
        when = datetime.now() + timedelta(days=1)
        pg.locator("#when").fill(when.strftime("%Y-%m-%dT%H:%M"))
        with pg.expect_download(timeout=4500) as d:
            pg.locator("#btn-export-ics").click()
        data = d.value.path().read_bytes()
        assert max(map(len, data.split(b"\r\n"))) <= 75
        ics = data.decode().replace("\r\n ", "")
        assert "\r\nBEGIN:VALARM\r\n" in ics and "RRULE" not in ics and "直达地铁" in ics
        assert ics.count("\r\nBEGIN:VEVENT\r\n") == 1
        assert when.astimezone().astimezone(__import__("datetime").timezone.utc).strftime("%Y%m%dT%H%M00Z") in ics
        pg.screenshot(path=tmp_path / "ready.png", full_page=True)
        bad = plan()
        bad["destination"] = "长名称测试" * 27
        bad["routes"][1]["carbon_unit"] = "kgCO2e/人次"
        bad["routes"][1].pop("cost_yuan")
        bad["routes"][1]["line"] = "长" * 180
        pg.set_content(render(bad))
        assert pg.locator('[data-focus="carbon"]').is_disabled()
        assert pg.locator('[data-focus="cost"]').is_disabled()
        assert not pg.evaluate("document.documentElement.scrollWidth>innerWidth")
        pg.set_content(render({}, gates=None))
        assert "暂无可比较" in pg.locator("#route-list").inner_text()
        assert not errors
    finally:
        pg.close()


def test_current_weights_and_structured_directions():
    data = plan()
    data["weights"] = dict(carbon=0, cost=.2, duration=.7, weather=.1)
    data["routes"][1]["steps"] = [{"instruction":"过街走天桥"}]
    html = render(data)
    assert 'id="w-time" type="range" min="0" max="100" value="70"' in html
    assert "过街走天桥" in html
