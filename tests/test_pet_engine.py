"""
任务3 P3: 宠物养成模块单元测试
覆盖:
  1. 数值同步(行为→奖励→状态)
  2. 形态解锁(co2 阈值)
  3. 互动触发(pat/feed)
  4. 数据持久化(SQLite 7 张表)
  5. 边界异常场景

运行时 DATA_DIR 和 pytest --basetemp 均应指向 .dev-run，避免触及在线数据。
"""
import os
import sys
import sqlite3
from pathlib import Path

import pytest

# 任务3 P3-4: 设置 PYTHONPATH
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
os.environ.setdefault("DATA_DIR", str(PROJECT_ROOT / ".dev-run" / "pet-accounting-test-data"))


@pytest.fixture(autouse=True)
def isolated_pet_db(tmp_path, monkeypatch):
    """宠物和行为台账均独立；导入时的默认数据库也放在临时目录。"""
    import paths
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "defaults")
    from pet import constants
    test_db = tmp_path / "test_pet.db"
    monkeypatch.setattr(constants, "PET_DB_PATH", test_db)
    from pet import pet_engine as pe_mod
    monkeypatch.setattr(pe_mod, "_pet_engine", None)
    from user_profile import persistence
    ledger = persistence.BehaviorPersistence(str(tmp_path / "behavior_tracker.db"))
    monkeypatch.setattr(persistence, "_persistence", ledger)
    constants.init_pet_schema()
    yield test_db
    if pe_mod._pet_engine is not None:
        pe_mod._pet_engine._conn.close()
        pe_mod._pet_engine = None
    # 只关闭本测试台账的连接，不动其他测试或服务的数据库。
    from db import connection
    with connection._CACHE_LOCK:
        for key in list(connection._CACHE):
            if key[0] == ledger.db_path:
                conn, _ = connection._CACHE.pop(key)
                conn.close()


@pytest.fixture
def isolated_behavior_persistence(isolated_pet_db):
    from user_profile.persistence import get_behavior_persistence
    return get_behavior_persistence()


def electricity_details(saved_kwh, **overrides):
    """完整的自报节电输入，不让普通用电量被误认为节电。"""
    details = {
        "saved_kwh": saved_kwh,
        "period": "2026-10-01/2026-10-11",
        "baseline_description": "同一家庭、相同设备与相同日数的历史用电基线",
        "region": "北京",
    }
    details.update(overrides)
    return details


# ===== 1. 数值同步 =====

class TestBehaviorRewards:
    """测试 1: 行为→奖励→状态同步"""

    def test_bus_rewards(self):
        """公交 10km:活力+8/心情+3/币+2/经验+12"""
        from pet import get_pet_engine
        e = get_pet_engine()
        r = e.apply_behavior_rewards("u1", "bus", 10.0)
        assert r.co2_saved is None
        assert r.quantification["status"] == "unquantified"
        assert r.new_state.vitality == 58  # 50+8
        assert r.new_state.mood == 53     # 50+3
        assert r.new_state.coins == 2
        assert r.new_state.exp == 12
        assert r.new_state.total_co2_saved == 0
        assert r.to_dict()["reward_kind"] == "participation_points"

    def test_electricity_rewards(self):
        """节电 5kWh:饱食+8/心情+2/币+5/经验+8"""
        from pet import get_pet_engine
        e = get_pet_engine()
        r = e.apply_behavior_rewards("u1", "electricity", 5.0, details=electricity_details(5))
        assert r.co2_saved == pytest.approx(2.777)
        assert r.quantification["factor"]["geography"] == "北京"
        assert r.quantification["factor"]["reporting_year"] == 2023
        assert r.quantification["evidence_level"] == "self_reported"
        assert r.new_state.hunger == 58  # 50+8
        assert r.new_state.mood == 52     # 50+2
        assert r.new_state.coins == 5

    def test_recycle_rewards(self):
        """旧物回收 3kg:心情+15/经验+8/碎片+2"""
        from pet import get_pet_engine
        e = get_pet_engine()
        r = e.apply_behavior_rewards("u1", "recycle", 3.0)
        assert r.new_state.mood == 65     # 50+15
        assert r.new_state.fragments == 2
        assert r.co2_saved is None
        assert r.new_state.total_co2_saved == 0

    def test_plant_rewards(self):
        """植树 1 棵:饱食+5/心情+20/经验+20/碎片+3"""
        from pet import get_pet_engine
        e = get_pet_engine()
        r = e.apply_behavior_rewards("u1", "plant", 1.0)
        assert r.new_state.hunger == 55
        assert r.new_state.mood == 70
        assert r.new_state.fragments == 3
        assert r.co2_saved is None
        assert r.new_state.total_co2_saved == 0


# ===== 2. 形态解锁 =====

class TestAppearanceUnlock:
    """测试 2: 形态 co2 阈值触发"""

    def test_sprout_unlock_at_15kg(self):
        """累计 15kg CO2 → 触发 sprout(萌芽精灵)"""
        from pet import get_pet_engine
        e = get_pet_engine()
        e.apply_behavior_rewards("u1", "electricity", 20, details=electricity_details(20))
        assert e.get_state("u1").appearance == "seed"
        r = e.apply_behavior_rewards("u1", "electricity", 10, details=electricity_details(10))
        assert r.new_state.total_co2_saved == pytest.approx(16.662)
        assert r.new_state.appearance == "sprout"
        assert r.appearance_change == "sprout"

    def test_appearance_change_event(self):
        """形态变化返回 appearance_change 字段"""
        from pet import get_pet_engine
        e = get_pet_engine()
        changes = []
        for i in range(10):
            r = e.apply_behavior_rewards("u1", "electricity", 10, details=electricity_details(10))
            if r.appearance_change:
                changes.append(r.appearance_change)
        assert changes == ["sprout", "leaf"]

    def test_initial_appearance_seed(self):
        """新用户默认 seed(碳种子)"""
        from pet import get_pet_engine
        e = get_pet_engine()
        state = e.get_state("new_user_001")
        assert state.appearance == "seed"
        assert state.title() == "碳种子"


# ===== 3. 互动触发 =====

class TestInteractions:
    """测试 3: 抚摸/投喂/对话"""

    def test_pat_mood_increase(self):
        """抚摸:心情+2"""
        from pet import get_pet_engine
        e = get_pet_engine()
        r = e.pat("u1")
        assert r["ok"] is True
        assert r["mood"] == 52
        assert "💚" in r["msg"]

    def test_pat_caps_at_100(self):
        """抚摸心情封顶 100"""
        from pet import get_pet_engine
        e = get_pet_engine()
        # 直接 set 高心情
        state = e.get_state("u1")
        state.mood = 100
        e._save_state(state)
        r = e.pat("u1")
        assert r["mood"] == 100  # 封顶,不超

    def test_feed_solar(self):
        """投喂太阳能板:cost=3 币,hunger+20/mood+8/vitality+10"""
        from pet import get_pet_engine
        e = get_pet_engine()
        # 先赚币(electricity 3 次,每次 +5 币 = 15 币)
        for _ in range(3):
            e.apply_behavior_rewards("u1", "electricity", 10.0, details=electricity_details(10))
        # 记录投喂前(electricity 也会 +hunger 24)
        before = e.get_state("u1")
        r = e.feed("u1", "solar")
        assert r["ok"] is True
        assert r["item_name"] == "太阳能板"
        # 投喂后增量:solar +20,封顶 100
        assert r["state"]["hunger"] == min(100, before.hunger + 20)
        assert r["state"]["mood"] == min(100, before.mood + 8)
        assert r["state"]["vitality"] == min(100, before.vitality + 10)

    def test_feed_insufficient_coins(self):
        """币不足时投喂失败"""
        from pet import get_pet_engine
        e = get_pet_engine()
        r = e.feed("u1", "fruit")  # fruit cost=20
        assert r["ok"] is False
        assert "精灵币不足" in r["msg"]

    def test_feed_invalid_item(self):
        """投喂不存在道具返回错误"""
        from pet import get_pet_engine
        e = get_pet_engine()
        r = e.feed("u1", "nonexistent")
        assert r["ok"] is False
        assert "道具不存在" in r["msg"]


# ===== 4. 数据持久化 =====

class TestPersistence:
    """测试 4: 7 张表数据持久化"""

    def test_pet_state_persists(self, isolated_pet_db):
        """pet 状态跨调用持久化"""
        from pet import get_pet_engine
        e = get_pet_engine()
        e.apply_behavior_rewards("u1", "bus", 10.0)
        # 模拟新进程
        from pet import pet_engine as pe_mod
        e._conn.close()
        pe_mod._pet_engine = None
        e2 = get_pet_engine()
        state = e2.get_state("u1")
        assert state.coins == 2
        assert state.total_co2_saved == 0

    def test_state_change_log_recorded(self, isolated_pet_db):
        """pet_state_change_log 每次行为写一条"""
        from pet import get_pet_engine
        e = get_pet_engine()
        for _ in range(3):
            e.apply_behavior_rewards("u1", "bus", 5.0)
        conn = sqlite3.connect(str(isolated_pet_db))
        n = conn.execute("SELECT COUNT(*) FROM pet_state_change_log WHERE user_id='u1'").fetchone()[0]
        conn.close()
        assert n == 3

    def test_carbon_log_synced(self, isolated_behavior_persistence):
        """显式节电估算写入隔离的新台账，缺写入不能默默通过。"""
        from pet import get_pet_engine
        e = get_pet_engine()
        r = e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="saving-1")
        assert r.carbon_log_synced is True
        report = isolated_behavior_persistence.get_carbon_report("u1")
        assert report["avoided_emission_kg"]["CO2"] == pytest.approx(2.777)
        assert report["actual_emission_kg"]["CO2"] is None
        assert report["legacy_count"] == 0
        assert len(report["entries"]) == 1
        entry = report["entries"][0]
        assert entry["source"] == "pet_engine"
        assert entry["stable_event_id"] == "pet:saving-1"
        assert entry["record_kind"] == "avoided_emission"
        assert entry["gas"] == "CO2"

    def test_appearance_unlock_persists(self, isolated_pet_db):
        """appearance_unlocks 表记录"""
        from pet import get_pet_engine
        e = get_pet_engine()
        e.apply_behavior_rewards("u1", "electricity", 30, details=electricity_details(30))
        conn = sqlite3.connect(str(isolated_pet_db))
        rows = conn.execute(
            "SELECT appearance_id FROM pet_appearance_unlocks WHERE user_id='u1'"
        ).fetchall()
        conn.close()
        assert ("sprout",) in rows


# ===== 5. 边界/异常 =====

class TestEdgeCases:
    """测试 5: 边界异常"""

    def test_empty_user_id(self, isolated_pet_db):
        """无有效用户身份不能创建带奖励的行为事件。"""
        from pet import get_pet_engine
        e = get_pet_engine()
        with pytest.raises(ValueError):
            e.apply_behavior_rewards("", "bus", 10.0)
        assert e._conn.execute("SELECT COUNT(*) FROM pets").fetchone()[0] == 0

    def test_unknown_behavior(self, isolated_pet_db):
        """未知行为被拒绝，不能写零减排冒充已核算。"""
        from pet import get_pet_engine
        e = get_pet_engine()
        with pytest.raises(ValueError):
            e.apply_behavior_rewards("u1", "unknown_type", 10.0)
        assert e._conn.execute("SELECT COUNT(*) FROM pet_behavior_receipts").fetchone()[0] == 0

    def test_negative_amount(self, isolated_pet_db):
        """负活动量明确拒绝，不发奖励。"""
        from pet import get_pet_engine
        e = get_pet_engine()
        with pytest.raises(ValueError):
            e.apply_behavior_rewards("u1", "bus", -10.0)
        assert e._conn.execute("SELECT COUNT(*) FROM pets").fetchone()[0] == 0

    def test_state_caps_at_100(self, isolated_pet_db):
        """hunger/mood/vitality 封顶 100"""
        from pet import get_pet_engine
        e = get_pet_engine()
        for _ in range(20):
            e.apply_behavior_rewards("u1", "plant", 1.0)
        state = e.get_state("u1")
        assert state.hunger <= 100
        assert state.mood <= 100
        assert state.vitality <= 100

    def test_level_max_50(self, isolated_pet_db):
        """等级上限 50"""
        from pet import get_pet_engine
        e = get_pet_engine()
        # 模拟 Lv 50
        state = e.get_state("u1")
        state.level = 50
        state.exp = 99999
        e._save_state(state)
        e.apply_behavior_rewards("u1", "plant", 1.0)
        state2 = e.get_state("u1")
        assert state2.level == 50  # 封顶

    def test_compute_pet_status_states(self):
        """6 种状态综合判定"""
        from pet.numeric_rules import compute_pet_status
        assert compute_pet_status(50, 50, 50) == "HEALTHY"
        assert compute_pet_status(20, 50, 50) == "HUNGRY"
        assert compute_pet_status(50, 20, 50) == "SAD"
        assert compute_pet_status(50, 50, 20) == "TIRED"
        assert compute_pet_status(80, 80, 80) == "SUPER"
        assert compute_pet_status(0, 0, 0) == "CRITICAL"

    def test_participation_reward_not_multiplied_by_amount(self, isolated_pet_db):
        """参与奖励每次固定，既不按数量膨胀也不伪造植树减排。"""
        from pet import get_pet_engine
        e = get_pet_engine()
        # 一次投大量,验证 cap
        r = e.apply_behavior_rewards("u1", "plant", 100.0)
        # exp 增量 20 (BEHAVIOR_REWARDS 中 plant=20),应小于 cap=500
        assert r.rewards["exp"] == 20
        assert r.co2_saved is None


# ===== 6. 技能系统 =====

class TestSkills:
    """测试 6: 技能解锁"""

    def test_skills_at_low_level(self, isolated_pet_db):
        """Lv 1 仅 1 技能解锁"""
        from pet import get_pet_engine
        e = get_pet_engine()
        skills = e.get_skills("u1")
        unlocked = [s for s in skills if s["unlocked"]]
        assert len(unlocked) == 1
        assert unlocked[0]["id"] == "skill_today_summary"

    def test_skills_at_lv_15(self, isolated_pet_db):
        """Lv 15 多个技能解锁"""
        from pet import get_pet_engine
        e = get_pet_engine()
        state = e.get_state("u1")
        state.level = 15
        e._save_state(state)
        skills = e.get_skills("u1")
        unlocked = [s["id"] for s in skills if s["unlocked"]]
        assert "skill_score_card" in unlocked
        assert "skill_share_poster" in unlocked
        assert "advanced_carbon_footprint" in unlocked

    def test_skills_record_use(self, isolated_pet_db):
        """技能使用记录"""
        from pet import get_pet_engine
        e = get_pet_engine()
        e.record_skill_use("u1", "skill_today_summary", {"test": True})
        conn = sqlite3.connect(str(isolated_pet_db))
        n = conn.execute(
            "SELECT COUNT(*) FROM pet_skill_uses WHERE user_id='u1' AND skill_id='skill_today_summary'"
        ).fetchone()[0]
        conn.close()
        assert n == 1


# ===== 7. 端到端集成 =====

class TestIntegration:
    """测试 7: 端到端用户旅程"""

    def test_full_user_journey(self, isolated_pet_db):
        """完整流程:录入行为→升级→形态变化→互动"""
        from pet import get_pet_engine
        e = get_pet_engine()
        user = "journey_user_001"

        # 步骤 1: 录入 5 次带基线的节电，再录入一次植树参与行为。
        for _ in range(5):
            e.apply_behavior_rewards(user, "electricity", 10, details=electricity_details(10))
        e.apply_behavior_rewards(user, "plant", 1.0)
        state = e.get_state(user)
        assert state.appearance == "sprout"
        assert state.fragments == 3
        assert state.coins == 25
        assert state.total_co2_saved == pytest.approx(27.77)

        # 步骤 2: 抚摸 + 投喂
        e.pat(user)
        assert e.feed(user, "solar")["ok"] is True
        state2 = e.get_state(user)
        # 心情 / 饱食应增加(投喂后)
        assert state2.mood >= state.mood
        assert state2.hunger >= state.hunger

        # 步骤 3: 技能列表
        skills = e.get_skills(user)
        assert isinstance(skills, list)
        assert len(skills) > 0

        # 步骤 4: 状态变更日志
        conn = sqlite3.connect(str(isolated_pet_db))
        n = conn.execute(
            "SELECT COUNT(*) FROM pet_state_change_log WHERE user_id=?", (user,)
        ).fetchone()[0]
        conn.close()
        assert n == 6


class TestCarbonAccounting:
    """未知值、计划和不同气体在宠物与台账中的边界。"""

    @pytest.mark.parametrize("behavior", ["bus", "plant", "water", "recycle", "purchase"])
    def test_unsupported_quantification_keeps_unknown(self, behavior, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        result = e.apply_behavior_rewards("u1", behavior, 1, event_id="unknown")
        assert result.co2_saved is None
        assert result.quantification["actual_emission_kg"] is None
        assert result.quantification["avoided_emission_kg"] is None
        assert result.quantification["status"] == "unquantified"
        assert result.new_state.to_dict()["total_co2_saved"] is None
        assert result.new_state.to_dict()["carbon_status"] == "unquantified"
        assert e.get_state("u1").to_dict()["total_co2_saved"] is None
        report = isolated_behavior_persistence.get_carbon_report("u1")
        assert report["avoided_emission_kg"] == {"CO2": None, "CO2e": None}
        assert report["unquantified_count"] == 1
        assert report["entries"][0]["amount_kg"] is None

    @pytest.mark.parametrize("missing_field", ["saved_kwh", "period", "baseline_description"])
    def test_incomplete_electricity_claim_no_rewards(self, missing_field):
        from pet import get_pet_engine
        details = electricity_details(5)
        details.pop(missing_field)
        e = get_pet_engine()
        before = e.get_state("u1").to_dict()
        result = e.apply_behavior_rewards("u1", "electricity", 5, details=details)
        assert result.co2_saved is None
        assert result.rewards == {}
        assert result.new_state.coins == before["coins"]
        assert result.new_state.exp == before["exp"]
        assert result.new_state.to_dict()["total_co2_saved"] is None
        assert result.quantification["missing_fields"]

    def test_bare_electricity_amount_no_rewards(self):
        from pet import get_pet_engine
        e = get_pet_engine()
        result = e.apply_behavior_rewards("u1", "electricity", 100)
        assert result.co2_saved is None
        assert result.rewards == {}
        assert result.new_state.coins == result.new_state.exp == 0
        assert result.new_state.to_dict()["total_co2_saved"] is None

    @pytest.mark.parametrize("behavior", ["electricity", "bus", "plant"])
    def test_planned_behavior_has_no_reward_or_completed_total(self, behavior, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        before = e.get_state("u1").to_dict()
        details = electricity_details(5, evidence_level="planned") if behavior == "electricity" else {"evidence_level": "planned"}
        result = e.apply_behavior_rewards("u1", behavior, 5, details=details, event_id="plan-1")
        assert result.rewards == {}
        assert result.co2_saved is None
        assert e.get_state("u1").to_dict() == before
        assert result.new_state.to_dict() == before
        assert e._conn.execute("SELECT COUNT(*) FROM pet_state_change_log").fetchone()[0] == 0
        report = isolated_behavior_persistence.get_carbon_report("u1")
        assert report["avoided_emission_kg"] == {"CO2": None, "CO2e": None}
        assert all(entry["evidence_level"] == "planned" for entry in report["entries"])
        if behavior == "electricity":
            assert report["planned_emission_kg"]["avoided_emission"]["CO2"] == pytest.approx(2.777)

    def test_co2e_and_co2_remain_separate(self, isolated_behavior_persistence):
        from pet import get_pet_engine
        from carbon.accounting import ELECTRICITY_LIFECYCLE_BOUNDARY
        e = get_pet_engine()
        lifecycle = e.apply_behavior_rewards(
            "u1", "electricity", 5,
            details=electricity_details(5, boundary=ELECTRICITY_LIFECYCLE_BOUNDARY), event_id="lifecycle",
        )
        assert lifecycle.quantification["gas"] == "CO2e"
        assert lifecycle.quantification["avoided_emission_kg"] == pytest.approx(2.8885)
        assert lifecycle.co2_saved is None
        assert lifecycle.new_state.to_dict()["total_co2_saved"] is None
        assert lifecycle.new_state.quantified_carbon_events == 0
        assert lifecycle.new_state.coins == 5
        operational = e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="operational")
        state = e.get_state("u1")
        assert operational.co2_saved == pytest.approx(2.777)
        assert state.total_co2_saved == pytest.approx(2.777)
        assert state.quantified_carbon_events == 1
        assert state.to_dict()["carbon_status"] == "estimated_self_reported"
        report = isolated_behavior_persistence.get_carbon_report("u1")
        assert report["avoided_emission_kg"] == pytest.approx({"CO2": 2.777, "CO2e": 2.8885})
        assert report["actual_emission_kg"] == {"CO2": None, "CO2e": None}

    def test_known_zero_reduction_is_distinct_from_unknown(self, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        result = e.apply_behavior_rewards(
            "u1", "electricity", 100,
            details=electricity_details(0, baseline_kwh=100, actual_kwh=100), event_id="zero-saving",
        )
        assert result.co2_saved == 0
        assert result.rewards == {}
        assert result.new_state.quantified_carbon_events == 1
        assert result.new_state.to_dict()["total_co2_saved"] == 0
        assert result.new_state.to_dict()["carbon_status"] == "estimated_self_reported"
        assert e.get_state("u1").to_dict()["total_co2_saved"] == 0
        report = isolated_behavior_persistence.get_carbon_report("u1")
        assert report["avoided_emission_kg"]["CO2"] == 0
        assert report["actual_emission_kg"]["CO2"] == pytest.approx(55.54)

    def test_codex_accumulates_and_unlocks_at_crossing(self):
        from pet import get_pet_engine
        e = get_pet_engine()
        first = e.apply_behavior_rewards("u1", "plant", 4, event_id="plant-4")
        assert first.codex_unlocks == []
        crossing = e.apply_behavior_rewards("u1", "plant", 1, event_id="plant-1")
        assert crossing.codex_unlocks == ["codex_plant"]
        replay = e.apply_behavior_rewards("u1", "plant", 1, event_id="plant-1")
        assert replay.duplicate is True
        assert e._conn.execute("SELECT progress FROM pet_codex WHERE user_id='u1' AND codex_id='codex_plant'").fetchone()[0] == 5
        assert e.get_state("u1").to_dict()["total_co2_saved"] is None

    @pytest.mark.parametrize("amount", [-1, 0, float("nan"), float("inf"), -float("inf"), True, "invalid"])
    def test_invalid_activity_rejected_before_writes(self, amount, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        with pytest.raises(ValueError):
            e.apply_behavior_rewards("u1", "bus", amount, event_id="invalid")
        assert e._conn.execute("SELECT COUNT(*) FROM pets").fetchone()[0] == 0
        assert e._conn.execute("SELECT COUNT(*) FROM pet_behavior_receipts").fetchone()[0] == 0
        assert isolated_behavior_persistence.get_carbon_report("u1")["entries"] == []

    @pytest.mark.parametrize("field", ["saved_kwh", "baseline_kwh", "actual_kwh"])
    @pytest.mark.parametrize("value", [-1, float("nan"), float("inf")])
    def test_invalid_detail_quantity_rejected(self, field, value):
        from pet import get_pet_engine
        e = get_pet_engine()
        details = electricity_details(5)
        details[field] = value
        with pytest.raises(ValueError):
            e.apply_behavior_rewards("u1", "electricity", 5, details=details)
        assert e._conn.execute("SELECT COUNT(*) FROM pets").fetchone()[0] == 0


class TestBehaviorIdempotency:
    def test_same_event_reward_and_ledger_once(self, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        first = e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="same-event")
        duplicate = e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="same-event")
        assert first.duplicate is False
        assert duplicate.duplicate is True
        assert duplicate.event_id == first.event_id
        assert duplicate.new_state.to_dict() == first.new_state.to_dict()
        state = e.get_state("u1")
        assert state.coins == 5 and state.exp == 8
        assert state.total_co2_saved == pytest.approx(2.777)
        assert state.quantified_carbon_events == 1
        assert e._conn.execute("SELECT COUNT(*) FROM pet_behavior_receipts").fetchone()[0] == 1
        assert e._conn.execute("SELECT COUNT(*) FROM pet_state_change_log").fetchone()[0] == 1
        progress = e._conn.execute("SELECT progress FROM pet_codex WHERE user_id='u1' AND codex_id='codex_electricity'").fetchone()[0]
        assert progress == 5
        assert len(isolated_behavior_persistence.get_carbon_report("u1")["entries"]) == 1

    def test_unknown_result_replay_preserves_none(self):
        from pet import get_pet_engine
        e = get_pet_engine()
        first = e.apply_behavior_rewards("u1", "bus", 10, event_id="unknown-event")
        duplicate = e.apply_behavior_rewards("u1", "bus", 10, event_id="unknown-event")
        assert duplicate.duplicate is True
        assert duplicate.new_state.to_dict() == first.new_state.to_dict()
        assert duplicate.new_state.to_dict()["total_co2_saved"] is None
        assert duplicate.new_state.total_co2_saved == 0
        assert e.get_state("u1").coins == 2

    def test_same_event_id_for_different_users_isolated(self, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        one = e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="shared-id")
        two = e.apply_behavior_rewards("u2", "electricity", 10, details=electricity_details(10), event_id="shared-id")
        assert one.duplicate is False and two.duplicate is False
        assert e.get_state("u1").total_co2_saved == pytest.approx(2.777)
        assert e.get_state("u2").total_co2_saved == pytest.approx(5.554)
        for uid, expected in (("u1", 2.777), ("u2", 5.554)):
            report = isolated_behavior_persistence.get_carbon_report(uid)
            assert report["avoided_emission_kg"]["CO2"] == pytest.approx(expected)
            assert len(report["entries"]) == 1
            assert report["entries"][0]["user_id"] == uid
        assert e._conn.execute("SELECT COUNT(*) FROM pet_behavior_receipts").fetchone()[0] == 2

    @pytest.mark.parametrize("conflict", ["amount", "details", "behavior"])
    def test_same_event_changed_payload_rejected(self, conflict, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="fixed")
        before = e.get_state("u1").to_dict()
        amount, behavior, details = 5, "electricity", electricity_details(5)
        if conflict == "amount":
            amount, details = 6, electricity_details(6)
        elif conflict == "details":
            details["region"] = "广东"
        else:
            behavior = "bus"
        with pytest.raises(ValueError, match="event_id"):
            e.apply_behavior_rewards("u1", behavior, amount, details=details, event_id="fixed")
        assert e.get_state("u1").to_dict() == before
        assert e._conn.execute("SELECT COUNT(*) FROM pet_state_change_log").fetchone()[0] == 1
        assert len(isolated_behavior_persistence.get_carbon_report("u1")["entries"]) == 1

    @pytest.mark.parametrize("event_id", ["", "   ", "x" * 129, 123])
    def test_invalid_event_id_rejected(self, event_id):
        from pet import get_pet_engine
        e = get_pet_engine()
        with pytest.raises(ValueError):
            e.apply_behavior_rewards("u1", "bus", 10, event_id=event_id)
        assert e._conn.execute("SELECT COUNT(*) FROM pets").fetchone()[0] == 0


class TestBehaviorOutboxAndTransactions:
    @pytest.mark.parametrize("failure_point", ["before_ledger_commit", "after_ledger_commit"])
    def test_failed_ledger_retries_without_double_reward(self, failure_point, isolated_behavior_persistence, monkeypatch):
        from pet import get_pet_engine
        e = get_pet_engine()
        original = isolated_behavior_persistence.record_carbon_quantification

        def fail_write(**kwargs):
            if failure_point == "after_ledger_commit":
                original(**kwargs)
            raise sqlite3.OperationalError("injected ledger outage")

        monkeypatch.setattr(isolated_behavior_persistence, "record_carbon_quantification", fail_write)
        first = e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="retry-me")
        assert first.carbon_log_synced is False
        assert first.new_state.coins == 5
        assert e._conn.execute("SELECT ledger_synced FROM pet_behavior_receipts").fetchone()[0] == 0
        monkeypatch.setattr(isolated_behavior_persistence, "record_carbon_quantification", original)
        state = e.get_state("u1")  # 状态读取也能恢复待写的 outbox。
        assert state.coins == 5 and state.exp == 8
        assert state.total_co2_saved == pytest.approx(2.777)
        assert e._conn.execute("SELECT ledger_synced FROM pet_behavior_receipts").fetchone()[0] == 1
        replay = e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="retry-me")
        assert replay.duplicate is True and replay.carbon_log_synced is True
        assert e.get_state("u1").coins == 5
        report = isolated_behavior_persistence.get_carbon_report("u1")
        assert len(report["entries"]) == 1
        assert report["avoided_emission_kg"]["CO2"] == pytest.approx(2.777)

    def test_outbox_acknowledgement_failure_rolls_back_and_recovers(self, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        e._conn.execute("""CREATE TRIGGER fail_ack BEFORE UPDATE OF ledger_synced ON pet_behavior_receipts
            WHEN NEW.ledger_synced=1 BEGIN SELECT RAISE(ABORT, 'injected acknowledgement failure'); END""")
        e._conn.commit()
        result = e.apply_behavior_rewards("u1", "electricity", 5, details=electricity_details(5), event_id="ack-event")
        assert result.carbon_log_synced is False
        assert e._conn.in_transaction is False
        assert e._conn.execute("SELECT ledger_synced FROM pet_behavior_receipts").fetchone()[0] == 0
        assert len(isolated_behavior_persistence.get_carbon_report("u1")["entries"]) == 1
        e._conn.execute("DROP TRIGGER fail_ack")
        e._conn.commit()
        recovered = e.get_state("u1")
        assert recovered.coins == 5
        assert recovered.total_co2_saved == pytest.approx(2.777)
        assert e._conn.execute("SELECT ledger_synced FROM pet_behavior_receipts").fetchone()[0] == 1
        assert len(isolated_behavior_persistence.get_carbon_report("u1")["entries"]) == 1

    @pytest.mark.parametrize("failing_table", [
        "pets", "pet_state_change_log", "pet_appearance_unlocks", "pet_habitat_unlocks",
        "pet_achievements", "pet_codex", "pet_behavior_receipts",
    ])
    def test_behavior_transaction_rolls_back_all_writes(self, failing_table, isolated_behavior_persistence):
        from pet import get_pet_engine
        e = get_pet_engine()
        before = e.get_state("u1").to_dict()
        tables = ["pet_state_change_log", "pet_appearance_unlocks", "pet_habitat_unlocks", "pet_achievements", "pet_codex", "pet_behavior_receipts"]
        # 表名来自上方固定白名单，不使用用户输入构造 SQL。
        e._conn.execute(f"CREATE TRIGGER abort_behavior BEFORE INSERT ON {failing_table} BEGIN SELECT RAISE(ABORT, 'injected behavior failure'); END")
        e._conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="injected behavior failure"):
            e.apply_behavior_rewards("u1", "electricity", 200, details=electricity_details(200), event_id="atomic")
        assert e._conn.in_transaction is False
        assert e._behavior_transaction is False
        assert e.get_state("u1").to_dict() == before
        for table in tables:
            assert e._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
        assert isolated_behavior_persistence.get_carbon_report("u1")["entries"] == []
        e._conn.execute("DROP TRIGGER abort_behavior")
        e._conn.commit()
        success = e.apply_behavior_rewards("u1", "electricity", 200, details=electricity_details(200), event_id="atomic")
        assert success.new_state.coins == 5
        assert success.new_state.total_co2_saved == pytest.approx(111.08)
        assert success.new_state.appearance == "leaf"
        assert len(isolated_behavior_persistence.get_carbon_report("u1")["entries"]) == 1

    def test_legacy_migration_preserves_historical_progress(self, tmp_path, monkeypatch, isolated_behavior_persistence):
        from pet import constants, get_pet_engine
        old_db = tmp_path / "pre_accounting_pet.db"
        with sqlite3.connect(str(old_db)) as conn:
            conn.execute("""CREATE TABLE pets (
                user_id TEXT PRIMARY KEY, level INTEGER DEFAULT 1, exp INTEGER DEFAULT 0,
                hunger INTEGER DEFAULT 50, mood INTEGER DEFAULT 50, vitality INTEGER DEFAULT 50,
                coins INTEGER DEFAULT 0, fragments INTEGER DEFAULT 0,
                appearance TEXT DEFAULT 'seed', habitat TEXT DEFAULT 'green_house',
                total_co2_saved REAL DEFAULT 0, consecutive_days INTEGER DEFAULT 0,
                last_active_date TEXT, last_decay_at TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )""")
            conn.execute("INSERT INTO pets(user_id,level,exp,coins,fragments,appearance,total_co2_saved) VALUES ('legacy',5,31,7,9,'sprout',35)")
        monkeypatch.setattr(constants, "PET_DB_PATH", old_db)
        constants.init_pet_schema()
        constants.init_pet_schema()  # 幂等迁移不会再次覆盖历史值。
        state = get_pet_engine().get_state("legacy")
        assert (state.level, state.exp, state.coins, state.fragments, state.appearance) == (5, 31, 7, 9, "sprout")
        assert state.total_co2_saved == 0
        assert state.legacy_total_co2_saved == 35
        assert state.to_dict()["total_co2_saved"] is None
        assert state.to_dict()["carbon_status"] == "unquantified"
        assert state.to_dict()["legacy_carbon_status"] == "legacy_unclassified"
        isolated_behavior_persistence.record_carbon("legacy", "bus", 35, source="legacy_test")
        report = isolated_behavior_persistence.get_carbon_report("legacy")
        assert report["legacy_count"] == 1
        assert report["legacy_records"][0]["amount_kg_co2e"] == 35
        assert report["legacy_records"][0]["gas"] == "unknown"
        assert report["avoided_emission_kg"] == {"CO2": None, "CO2e": None}
        assert report["actual_emission_kg"] == {"CO2": None, "CO2e": None}


class TestPetBehaviorRoute:
    @pytest.mark.parametrize("amount", [-1, float("nan"), float("inf")])
    def test_invalid_behavior_returns_400(self, amount, monkeypatch):
        from server.routers.pet import register_pet_routes
        from server import identity
        routes = {}

        class Registry:
            def add_route(self, method, path, handler, **kwargs):
                routes[(method, path)] = (handler, kwargs)

        class Handler:
            def send_json(self, body, status=200):
                self.body, self.status = body, status

        monkeypatch.setattr(identity, "resolve_user_id", lambda handler, data: "authenticated-user")
        register_pet_routes(Registry())
        route, options = routes[("POST", "/api/pet/apply")]
        assert options["auth_required"] is True
        handler = Handler()
        route(handler, {"behavior_type": "bus", "amount": amount})
        assert handler.status == 400
        assert handler.body["code"] == "INVALID_BEHAVIOR"

    def test_route_forwards_details_event_and_trusted_identity(self, monkeypatch):
        from server.routers.pet import register_pet_routes
        from server import identity
        routes = {}

        class Registry:
            def add_route(self, method, path, handler, **kwargs):
                routes[(method, path)] = handler

        class Handler:
            def send_json(self, body, status=200):
                self.body, self.status = body, status

        monkeypatch.setattr(identity, "resolve_user_id", lambda handler, data: "authenticated-user")
        register_pet_routes(Registry())
        handler = Handler()
        payload = {"user_id": "forged-user", "behavior_type": "electricity", "amount": 5,
                   "details": electricity_details(5), "event_id": "route-event"}
        route = routes[("POST", "/api/pet/apply")]
        route(handler, payload)
        assert handler.status == 200
        assert handler.body["result"]["co2_saved"] == pytest.approx(2.777)
        assert handler.body["result"]["new_state"]["user_id"] == "authenticated-user"
        assert handler.body["result"]["event_id"] == "route-event"
        route(handler, payload)
        assert handler.body["result"]["duplicate"] is True
