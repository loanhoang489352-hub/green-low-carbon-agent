import paths
from tests.test_energy_fast_response import energy_agent
from user_profile.utility_prefs import UtilityPrefStore


def test_energy_honors_saved_then_current_then_restores(energy_agent, monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    def plan(text):
        result = energy_agent._handle_energy_planning("u", text, "same", None, final_report=False, plan_stage="draft")
        return result.tool_result["energy"]["weights"]
    plan("我希望舒适优先")
    UtilityPrefStore().set("u", "energy", {"carbon": 1})
    assert plan("制定家庭节能方案")["carbon"] == 1
    assert plan("这次省钱优先")["cost"] > .25
    assert plan("制定家庭节能方案")["carbon"] == 1
