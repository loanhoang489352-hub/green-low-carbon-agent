"""Deep Optimization Normal / Abnormal / Boundary Verification Matrix (2027-01-02).

Covers:
1. CE-12.1 (Travel multimodal transfer & empty schedule redline)
2. CE-12.2 (Energy bill compare normalization, missing dates/days, 0 vs missing)
3. CE-12.3 (Real sandbox challenge receipt, disabled/require_container host_fallback=0, timeout tree cleanup)
4. CE-12.4 (Live search official citation, 429 retry<=1 -> free fallback -> 待核验, TTL now==expires_at, 302 SSRF 0 attempts)
5. 6 Frontier High-Risk Boundaries:
   - Cross-midnight TZ transfer & real-time delay -> connection_infeasible + fallback
   - High temp (>=37 / >=40) + Ozone (O3/AQI > 200) cycling gate + mask advice sanitizer
   - 2027 national subsidy expiry -> subsidy_cny=0 + NATIONAL_SUBSIDY_EXPIRED_CHECK_LOCAL
   - Midday PV dual-valley (night + 11:00-14:00) + residential tiered marginal tariff
   - HA W/kW unit normalization, unavailable->None, negative PV export split
   - IPMVP short-sample / low R2 / abrupt load -> unverified + reason_code, excluded from verified total
6. Normal / Abnormal / Boundary matrix across MCP green_domain_server, Travel mode short-circuit,
   energy micro-form domain_mining, city/appliance matching, and core prompt pruning.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


# =============================================================================
# CE-12.1 & Cross-Midnight TZ Transfer + Real-Time Delay
# =============================================================================


class TestCE12_1_TravelMultimodal:
    def _run_transfer(
        self,
        first_mile_arrive: str,
        trunk_depart: str = "2027-01-02T09:00:00+08:00",
        trunk_arrive: str = "2027-01-02T11:30:00+08:00",
        min_transfer_min: float = 15.0,
        delay_minutes: float = 0.0,
        service_date: str = "2027-01-02",
    ):
        from agent.travel.multimodal_optimizer import TripSegment, multimodal_trip_optimizer

        fm = TripSegment(
            segment_id="fm1",
            role="first_mile",
            mode="subway",
            service_date=service_date,
            origin_station="家",
            dest_station="虹桥火车站",
            depart_time="2027-01-02T08:00:00+08:00",
            arrive_time=first_mile_arrive,
            fare_cny=5.0,
            co2_kg=0.3,
            availability="available",
            delay_minutes=delay_minutes,
        )
        tr = TripSegment(
            segment_id="G102",
            role="trunk",
            mode="hsr",
            service_date=service_date,
            origin_station="虹桥火车站",
            dest_station="南京南站",
            depart_time=trunk_depart,
            arrive_time=trunk_arrive,
            fare_cny=134.5,
            co2_kg=3.2,
            availability="available",
            min_transfer_min=min_transfer_min,
        )
        lm = TripSegment(
            segment_id="lm1",
            role="last_mile",
            mode="subway",
            service_date=service_date,
            origin_station="南京南站",
            dest_station="目的地",
            depart_time="2027-01-02T11:45:00+08:00",
            arrive_time="2027-01-02T12:10:00+08:00",
            fare_cny=4.0,
            co2_kg=0.2,
            availability="available",
        )
        return multimodal_trip_optimizer([fm], [tr], [lm], default_min_transfer_min=min_transfer_min)

    def test_ce12_1_normal_0840_feasible(self):
        res = self._run_transfer("2027-01-02T08:40:00+08:00")
        assert len(res.feasible_plans) == 1

    def test_ce12_1_boundary_0845_feasible_and_0846_rejected(self):
        res_45 = self._run_transfer("2027-01-02T08:45:00+08:00")
        res_46 = self._run_transfer("2027-01-02T08:46:00+08:00")
        assert len(res_45.feasible_plans) == 1
        assert len(res_46.feasible_plans) == 0

    def test_ce12_1_abnormal_empty_schedules_unverified_zero_routes(self):
        from agent.travel.multimodal_optimizer import multimodal_trip_optimizer

        res = multimodal_trip_optimizer([], [], [], live_schedule_available=False)
        assert len(res.feasible_plans) == 0
        payload = json.dumps(res.to_dict() if hasattr(res, "to_dict") else str(res), ensure_ascii=False)
        assert "待核验" in payload
        assert "G102" not in payload

    def test_boundary_cross_midnight_tz_transfer_and_delay_infeasible(self):
        from agent.travel.multimodal_optimizer import TripSegment, multimodal_trip_optimizer

        def _make(delay_min: float):
            fm = TripSegment(
                segment_id="fm_night",
                role="first_mile",
                mode="subway",
                service_date="2027-01-02",
                origin_station="市中心",
                dest_station="虹桥站",
                depart_time="2027-01-02T23:10:00+08:00",
                arrive_time="2027-01-02T23:50:00+08:00",
                fare_cny=6.0,
                co2_kg=0.4,
                availability="available",
                delay_minutes=delay_min,
            )
            tr = TripSegment(
                segment_id="D901",
                role="trunk",
                mode="hsr",
                service_date="2027-01-03",
                origin_station="虹桥站",
                dest_station="苏州北站",
                depart_time="2027-01-03T00:15:00+08:00",
                arrive_time="2027-01-03T00:45:00+08:00",
                fare_cny=40.0,
                co2_kg=1.1,
                availability="available",
                min_transfer_min=15.0,
            )
            return multimodal_trip_optimizer([fm], [tr], None, default_min_transfer_min=15.0)

        ok = _make(0.0)
        assert len(ok.feasible_plans) == 1

        delayed = _make(15.0)
        assert len(delayed.feasible_plans) == 0
        assert len(delayed.unreachable_plans) >= 1
        bad = delayed.unreachable_plans[0]
        assert bad.connection_infeasible is True
        assert bad.delay_propagated_min >= 15.0
        assert len(bad.fallback_options) >= 1


# =============================================================================
# CE-12.2: Energy Bill Compare (Normal / Abnormal / Boundary)
# =============================================================================


class TestCE12_2_EnergyBillCompare:
    def test_ce12_2_normal_daily_normalized_zero_change(self):
        from agent.tools.energy_bill_compare import EnergyBillCompareTool

        tool = EnergyBillCompareTool()
        res = tool.execute(
            previous={"energy_kwh": 280.0, "days": 28, "billed_amount_cny": 168.0},
            current={"energy_kwh": 620.0, "days": 62, "billed_amount_cny": 372.0},
        )
        assert res.success is True
        d = res.data
        assert d["daily_avg_kwh"] == [pytest.approx(10.0, abs=1e-4), pytest.approx(10.0, abs=1e-4)]
        assert d["daily_pct_change"] == pytest.approx(0.0, abs=1e-4)

    def test_ce12_2_abnormal_missing_days_and_dates_returns_none(self):
        from agent.tools.energy_bill_compare import EnergyBillCompareTool

        tool = EnergyBillCompareTool()
        res = tool.execute(
            previous={"energy_kwh": 280.0, "days": 28, "billed_amount_cny": 168.0},
            current={"energy_kwh": 620.0, "billed_amount_cny": 372.0},
        )
        assert res.data.get("daily_pct_change") is None

    def test_ce12_2_boundary_measured_zero_vs_missing_never_auto_verified(self):
        from agent.tools.energy_bill_compare import EnergyBillCompareTool

        tool = EnergyBillCompareTool()
        res_zero = tool.execute(
            previous={"energy_kwh": 280.0, "days": 28, "billed_amount_cny": 168.0},
            current={"energy_kwh": 0.0, "days": 30, "billed_amount_cny": 0.0},
        )
        assert res_zero.data["daily_pct_change"] in (pytest.approx(-1.0, abs=1e-4), pytest.approx(-100.0, abs=1e-4))
        assert res_zero.data.get("saving_estimate") is None

        res_missing = tool.execute(
            previous={"energy_kwh": 280.0, "days": 28, "billed_amount_cny": 168.0},
            current={"energy_kwh": None, "days": 30, "billed_amount_cny": None},
        )
        assert res_missing.data.get("daily_pct_change") is None
        assert res_missing.data.get("saving_estimate") is None


# =============================================================================
# CE-12.3: Real Sandbox Execution, Disabled Fail-Closed & Timeout Tree Cleanup
# =============================================================================


class TestCE12_3_RealSandbox:
    def test_ce12_3_normal_challenge_receipt_and_temp_writable(self):
        from agent.sandbox_runtime import sandbox_self_check

        nonce = f"chk_{int(time.time() * 1000)}"
        diag = sandbox_self_check(challenge=nonce, force=True)
        assert diag["ok"] is True
        assert diag["challenge"] == nonce
        assert diag["challenge_echo_ok"] is True
        assert diag["temp_writable"] is True
        assert diag["env_sanitized"] is True
        if os.name == "nt":
            assert diag["job_enforced"] is True

    def test_ce12_3_abnormal_disabled_or_require_container_refuses_zero_host_fallback(self, monkeypatch):
        from utils.sandbox_docker import get_sandbox_executor

        monkeypatch.setenv("GREEN_AGENT_SANDBOX_BACKEND", "disabled")
        with pytest.raises(RuntimeError, match="sandbox_disabled"):
            get_sandbox_executor()

        monkeypatch.setenv("GREEN_AGENT_SANDBOX_BACKEND", "docker")
        with patch("utils.sandbox_docker.is_docker_available", return_value=False):
            with pytest.raises(RuntimeError, match="docker_sandbox_unavailable"):
                get_sandbox_executor(require_container=True)

    def test_ce12_3_boundary_timeout_kills_process_tree_and_bounds_stdout(self, tmp_path):
        from utils.sandbox import SandboxPolicy, SandboxProfile, run_sandboxed

        marker = tmp_path / "child_pid.txt"
        code = (
            "import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(30)'])\n"
            f"open({str(marker)!r}, 'w').write(str(p.pid))\n"
            "time.sleep(30)\n"
        )
        t0 = time.monotonic()
        res = run_sandboxed(
            sys.executable,
            ["-I", "-c", code],
            timeout=1.0,
            cwd=str(tmp_path),
            profile=SandboxProfile(policy=SandboxPolicy.ARTIFACT_RENDER, timeout_seconds=1.0),
        )
        elapsed = time.monotonic() - t0
        assert res.timed_out is True
        assert elapsed < 4.5
        if marker.exists():
            child_pid = int(marker.read_text().strip())
            time.sleep(0.3)
            if os.name == "nt":
                chk = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {child_pid}", "/NH"],
                    capture_output=True,
                    text=True,
                )
                assert str(child_pid) not in chk.stdout

        noisy = run_sandboxed(
            sys.executable,
            ["-I", "-c", "print('A' * 500000)"],
            timeout=5.0,
            max_output_bytes=2048,
            cwd=str(tmp_path),
            profile=SandboxProfile(policy=SandboxPolicy.ARTIFACT_RENDER, max_output_bytes=2048),
        )
        assert noisy.ok is True
        assert len(noisy.stdout.encode("utf-8")) <= 2048

    def test_ce12_3_abnormal_sensitive_cwd_blocked(self):
        from utils.sandbox import SandboxPolicy, SandboxProfile, run_sandboxed

        res = run_sandboxed(
            sys.executable,
            ["-I", "-c", "print('hi')"],
            cwd=str(ROOT / "data-prod"),
            profile=SandboxProfile(policy=SandboxPolicy.READ_ONLY),
        )
        assert res.ok is False


# =============================================================================
# CE-12.4: Live Search (Official Citation, 429->Fallback->待核验, TTL, 302 SSRF)
# =============================================================================


class TestCE12_4_LiveSearchAndSSRF:
    def test_ce12_4_normal_official_citation_fields(self, monkeypatch):
        from agent.tools.extended import LiveSearchTool

        tool = LiveSearchTool()
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")
        fake_tavily = {
            "results": [
                {
                    "title": "普通博客解读2027电价",
                    "url": "https://blog.example.com/post/1",
                    "content": "一般性讨论",
                    "published_date": "2027-01-01",
                    "score": 0.9,
                },
                {
                    "title": "国家发展改革委关于分时电价政策通知",
                    "url": "https://www.ndrc.gov.cn/xxgk/zcfb/tz/202701/t20270101.html",
                    "content": "完善居民分时电价与午间光伏低谷机制",
                    "published_date": "2027-01-01",
                    "score": 0.85,
                },
            ]
        }
        with patch.object(tool, "_post_json", return_value=fake_tavily):
            res = tool.execute(query="2027 国家发改委 分时电价", max_results=3)
        assert res.success is True
        top = res.data["results"][0]
        assert "ndrc.gov.cn" in top["url"]
        assert top["authority_tier"] == "tier_a_official"
        assert top["published_date"] == "2027-01-01"
        assert "分时电价" in top["snippet"]

    def test_ce12_4_abnormal_429_retry_max_once_then_fallback_then_unverified(self, monkeypatch):
        from agent.tools.extended import LiveSearchTool

        tool = LiveSearchTool()
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")
        tavily_calls = []

        def _fake_429(*args, **kwargs):
            tavily_calls.append(1)
            raise urllib.error.HTTPError(
                url="https://api.tavily.com/search",
                code=429,
                msg="Too Many Requests",
                hdrs={},
                fp=None,
            )

        ddg_fallback = [
            {
                "title": "生态环境部碳排放因子公告",
                "url": "https://www.mee.gov.cn/xxgk2018/202701.html",
                "content": "2027年电网排放因子更新说明",
                "snippet": "2027年电网排放因子更新说明",
                "published_date": "2027-01-02",
                "score": 0.7,
                "domain": "www.mee.gov.cn",
                "authority_tier": "tier_a_official",
            }
        ]
        with patch.object(tool, "_post_json", side_effect=_fake_429):
            with patch.object(tool, "_search_duckduckgo", return_value=ddg_fallback) as mock_ddg:
                res = tool.execute(query="2027 电网排放因子", max_results=3)
        assert len(tavily_calls) <= 2
        assert mock_ddg.called
        assert res.success is True

        tool2 = LiveSearchTool()
        with patch.object(tool2, "_post_json", side_effect=_fake_429):
            with patch.object(tool2, "_search_duckduckgo", side_effect=RuntimeError("offline")):
                res_fail = tool2.execute(query="2027 补贴", max_results=3)
        assert res_fail.success is False
        assert res_fail.data["degraded"] is True
        assert res_fail.data["verification_status"] == "待核验"
        assert res_fail.data["results"] == []

    def test_ce12_4_boundary_ttl_exact_expiry_not_reused(self, monkeypatch):
        from agent.tools.extended import LiveSearchTool

        clock = [1000.0]
        tool = LiveSearchTool(cache_ttl_seconds=60.0, now_fn=lambda: clock[0])
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")
        call_count = [0]

        def _fake_post(*args, **kwargs):
            call_count[0] += 1
            return {
                "results": [
                    {
                        "title": f"Result #{call_count[0]}",
                        "url": "https://www.gov.cn/test.html",
                        "content": "官方通知",
                        "published_date": "2027-01-02",
                    }
                ]
            }

        with patch.object(tool, "_post_json", side_effect=_fake_post):
            tool.execute(query="TTL边界测试", max_results=2)
            clock[0] = 1059.9
            r2 = tool.execute(query="TTL边界测试", max_results=2)
            assert call_count[0] == 1 and r2.data["results"][0]["title"] == "Result #1"
            clock[0] = 1060.0  # Exact now == expires_at
            r3 = tool.execute(query="TTL边界测试", max_results=2)
            assert call_count[0] == 2 and r3.data["results"][0]["title"] == "Result #2"

    def test_ce12_4_boundary_302_redirect_to_unauthorized_target_zero_dials(self):
        from utils.egress_guard import EgressBlockedError, safe_urllib_urlopen

        dialed_hosts = []

        def _fake_resolver(host, port):
            if host == "public.example.com":
                return ["93.184.216.34"]
            return ["169.254.169.254"]

        def _fake_opener(target):
            dialed_hosts.append(target.host)
            if target.host == "public.example.com":
                return (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b"")
            return (200, {}, b"SHOULD_NEVER_REACH")

        with pytest.raises(EgressBlockedError):
            safe_urllib_urlopen(
                "https://public.example.com/start",
                resolver=_fake_resolver,
                opener=_fake_opener,
            )
        assert dialed_hosts == ["public.example.com"]


# =============================================================================
# 6 Frontier High-Risk Boundaries + Domain Fixes
# =============================================================================


class TestFrontierSixBoundariesAndDomainFixes:
    def test_high_temp_and_ozone_safety_gate_plus_mask_sanitizer(self):
        from agent.travel.plan_check import evaluate_cycling_weather, sanitize_cycling_advice

        ok_o3, _ = evaluate_cycling_weather({"temp_c": 26, "aqi_overall": 95, "aqi_o3": 215, "aqi_pm25": 40})
        assert ok_o3 is False

        ok_40, _ = evaluate_cycling_weather({"temp_c": 40.5, "aqi_overall": 50})
        assert ok_40 is False

        ok_37, _ = evaluate_cycling_weather({"temp_c": 37.5, "aqi_overall": 60})
        assert ok_37 is False

        cleaned = sanitize_cycling_advice("臭氧超标时建议戴普通口罩高强度骑行通勤。")
        assert "戴普通口罩高强度骑行" not in cleaned

    def test_2027_national_subsidy_expiry_warning(self):
        from agent.energy.lcc_and_pv_scheduler import appliance_lifecycle_cost

        res = appliance_lifecycle_cost(
            years=10,
            electricity_price_cny_per_kwh=0.6,
            repair_cost_cny=400.0,
            repair_annual_kwh=1100.0,
            replace_purchase_cost_cny=3600.0,
            replace_annual_kwh=750.0,
            subsidy_cny=600.0,
            purchase_year=2027,
            appliance_category="air_conditioner",
            verified_local_subsidy=False,
        )
        assert res["applied_subsidy_cny"] == 0.0 and res["subsidy_cny"] == 0.0
        assert "NATIONAL_SUBSIDY_EXPIRED_CHECK_LOCAL" in res.get("warnings", [])

    def test_midday_pv_dual_valley_and_tiered_marginal_tariff(self):
        from agent.energy.lcc_and_pv_scheduler import build_tou_hourly_prices, pv_tou_scheduler

        prices = build_tou_hourly_prices(
            peak_price=0.95,
            flat_price=0.60,
            valley_price=0.30,
            valley_windows=[(22, 6), (11, 14)],
        )
        assert prices[12] == pytest.approx(0.30)
        assert prices[2] == pytest.approx(0.30)

        sched = pv_tou_scheduler(
            devices=[{"name": "洗衣机", "max_kw": 1.5, "energy_kwh": 1.5, "arrival_hour": 8, "departure_hour": 21}],
            buy_price=prices,
            max_power_kw=5.0,
            pv_gen_kwh=[0.0] * 11 + [2.5, 3.0, 2.5] + [0.0] * 10,
            valley_windows=[(22, 6), (11, 14)],
            cumulative_monthly_kwh=350.0,
        )
        assert sched["feasible"] is True
        washer_hours = sched["schedule"]["洗衣机"]
        assert sum(washer_hours[11:14]) == pytest.approx(1.5)

    def test_ha_power_unit_normalization_and_negative_pv_export(self):
        from agent.energy.meter_and_ha_adapter import normalize_ha_power_reading

        exp = normalize_ha_power_reading("-2500", unit="W")
        assert exp["grid_import_power"] == pytest.approx(0.0)
        assert exp["grid_export_power"] == pytest.approx(2.5)

        imp = normalize_ha_power_reading("1.8", unit="kW")
        assert imp["grid_import_power"] == pytest.approx(1.8)
        assert imp["grid_export_power"] == pytest.approx(0.0)

        unavail = normalize_ha_power_reading("unavailable", unit="W")
        assert unavail["grid_import_power"] is None
        assert unavail["grid_export_power"] is None

    def test_ipmvp_short_sample_unverified_and_excluded(self):
        from agent.energy.ipmvp_baseline import energy_baseline_estimator

        res = energy_baseline_estimator(
            baseline_periods=[
                {"period": f"2026-0{i}", "kwh": 300 + i * 10, "hdd": 50.0, "cdd": 20.0, "days": 30}
                for i in range(1, 6)
            ],
            reporting_periods=[{"period": "2026-06", "kwh": 250.0, "hdd": 10.0, "cdd": 80.0, "days": 30}],
        )
        assert res["status"] == "unverified"
        assert "SHORT_SAMPLE" in res["reason_codes"]
        assert res.get("verified_savings_kwh") is None

    def test_energy_micro_form_domain_mining_and_city_appliance_matching(self):
        from agent.energy.intake import _city_known
        from agent.energy.planner import EnergyPlanner
        from agent.energy.policies import lookup_city_pricing
        from user_profile.domain_mining import extract_household_patch

        patch_data = extract_household_patch(
            "补充精算参数：我家月均用电约260度，家里3口人，夏天空调常设26度，请更新家庭节能方案"
        )
        assert patch_data.get("monthly_electricity_kwh") == 260.0 or patch_data.get("monthly_electricity_bill", 0) > 0
        assert patch_data.get("family_size") == 3
        assert patch_data.get("ac_temp_setting") == 26

        assert _city_known("北京") is True
        assert lookup_city_pricing("北京市") is not None
        assert lookup_city_pricing("   ") is None

        planner = EnergyPlanner()
        assert planner._match_appliance_key("变频空调") is not None
        assert planner._match_appliance_key("双开门冰箱") is not None
        assert planner._match_appliance_key("滚筒洗衣机") is not None


# =============================================================================
# MCP Green Domain Server (3 New Keyless Tools) + Travel Mode Short-Circuit + Core
# =============================================================================


class TestMCPAndCostOptimizations:
    def test_mcp_green_domain_three_new_keyless_tools(self):
        spec = importlib.util.spec_from_file_location(
            "mcp_green_domain_server", str(ROOT / "scripts" / "mcp_green_domain_server.py")
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        t_old = mod._time_anchor(tz="Asia/Shanghai", now_iso="2026-12-31T23:59:59+08:00")
        t_new = mod._time_anchor(tz="Asia/Shanghai", now_iso="2027-01-01T00:00:00+08:00")
        assert t_old["year"] == 2026 and t_old["tariff_season"] == "winter"
        assert t_new["year"] == 2027 and t_new["date"] == "2027-01-01"

        pb = mod._appliance_payback_calc(
            "air_conditioner", 1100, 700, 3200, city="shanghai", year=2027
        )
        assert pb["subsidy_cny"] == 0.0
        assert "NATIONAL_SUBSIDY_EXPIRED_CHECK_LOCAL" in pb["warnings"]
        assert pb["annual_kwh_saved"] == pytest.approx(400.0)
        assert pb["payback_years"] > 0

        cmp_res = mod._commute_carbon_compare(10.0, 10, "shanghai")
        modes = [m["mode"] for m in cmp_res["modes"]]
        assert len(modes) == 7
        assert modes[0] in ("walk", "bike")
        assert modes[-1] == "ice_car"

    def test_travel_mode_short_circuit_avoids_unused_amap_calls(self, monkeypatch):
        from agent.tools.extended import TravelPlanningTool

        tool = TravelPlanningTool()
        monkeypatch.setenv("GAODE_API_KEY", "test-gaode-key")
        called_urls = []

        class _FakeResp:
            def __init__(self, payload: dict):
                self._raw = json.dumps(payload).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def _fake_urlopen(req, *args, **kwargs):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            called_urls.append(url)
            if "walking" in url:
                return _FakeResp({"status": "1", "route": {"paths": [{"distance": "1200", "duration": "900", "steps": []}]}})
            return _FakeResp({"status": "1", "route": {"paths": []}})

        def _fake_geocode(addr, *args, **kwargs):
            loc = "116.40,39.90" if "天安门" in addr else "116.46,39.91"
            if kwargs.get("details"):
                return {"location": loc, "city": "北京市", "formatted_address": f"北京市{addr}"}
            return loc

        with patch.object(tool, "_gaode_geocode", side_effect=_fake_geocode):
            with patch("utils.amap_http.urlopen", side_effect=_fake_urlopen):
                tool._gaode_route(
                    "天安门",
                    "国贸",
                    "北京市",
                    "test-gaode-key",
                    None,
                    mode="walking",
                )
        direction_calls = [u for u in called_urls if "direction" in u]
        assert len(direction_calls) == 1
        assert "walking" in direction_calls[0]

    def test_core_progressive_prompt_pruning_saves_tokens(self):
        from agent.core import GreenAgent
        from agent.tools import get_registry
        from agent.tools.extended import LiveSearchTool, TravelPlanningTool

        class _Dummy:
            pass

        reg = get_registry()
        added = []
        for t in (LiveSearchTool(), TravelPlanningTool()):
            if not reg.get(t.name):
                reg.register(t)
                added.append(t.name)
        try:
            dummy = _Dummy()
            full_prompt = GreenAgent._react_system_prompt(dummy, progressive_pruned=False)
            pruned_prompt = GreenAgent._react_system_prompt(dummy, progressive_pruned=True)
            assert len(pruned_prompt) < len(full_prompt)
        finally:
            for name in added:
                reg._tools.pop(name, None)
