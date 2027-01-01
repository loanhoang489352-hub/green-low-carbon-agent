"""Independent synthetic travel reports for the local skill admission gate."""
import json
from pathlib import Path
import subprocess


def report(route, **extra):
    script = """const api=require('./skills/low-carbon-travel/assets/report.js');
    process.stdout.write(api.build(JSON.parse(require('fs').readFileSync(0,'utf8'))).html);"""
    data = dict(request_kind="route", routes=[dict(type="铁路", **route)], **extra)
    return subprocess.run(["node", "-e", script], input=json.dumps(data), text=True,
                          encoding="utf8", capture_output=True, check=True,
                          cwd=Path(__file__).resolve().parents[1]).stdout


def test_partial_transfer_preserves_uncovered_distance():
    route = dict(carbon_status="partial", known_carbon_kg=2.365, carbon_unit="kgCO₂e/人次",
                 carbon_calculation=dict(distance_residual_km=12,
                    terms=[dict(distance_km=43, factor=0.055, emission_kg=2.365)]))
    html = report(route)
    assert "已知路段约 2.365 kg CO₂e/人·次（未计全程）" in html
    assert "已知路段小计" in html and "差额：12 km" in html
    assert "分段估算合计" not in html
    route["known_carbon_kg"] = 2.5
    assert "明细与结果不一致" in report(route)


def test_narrow_interval_and_boundary_only_zero():
    route = dict(carbon_unit="kgCO2/人次", carbon_kg_range=dict(low=.0003, high=.0004))
    assert "0.0003–0.0004 kg CO₂/人·次" in report(route)
    route["carbon_kg_range"]["high"] = .0003
    html = report(route)
    assert "0.0003 kg CO₂/人·次" in html and "0.0003–" not in html
    assert "仅车辆直接运行" in report(dict(carbon_status="available_boundary_limited", carbon_kg=0))


def test_untrusted_fourth_action_stays_inert_and_bounded():
    suggestions = [dict(action=f"建议{i}", basis=f"<img>依据{i}") for i in range(1, 6)]
    html = report(dict(carbon_kg=1), personalized_actions=suggestions)
    assert "口径待核实" in html and "&lt;img&gt;依据4" in html
    assert "建议5" not in html and "<img>" not in html
