"""Synthetic user flows through the real handler, task store, plan DB and confirmation."""
import json
import sqlite3

import pytest

from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_energy_handler_loop12 import MESSAGE, plan_count, reports


@pytest.fixture(autouse=True)
def isolated_stores(tmp_path, monkeypatch):
    from agent.cache import query_cache
    from memory import codex_memory
    monkeypatch.setattr(query_cache, '_cache_instance', None)
    monkeypatch.setattr(query_cache, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(codex_memory, '_DEFAULT_CODEX_MEMORY', None)


def draft(runtime):
    return runtime.agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id='1'*32)


def confirm(runtime, first, *, button=True):
    kwargs = {'plan_action': {'type': 'energy_confirm', 'plan_id': first.personalization_info['plan_id']}} if button else {}
    return runtime.agent.chat_enhanced('synthetic-a', '确认方案并生成完整家庭节能报告',
                                       conversation_id=first.conversation_id, command_id='2'*32, **kwargs)


@pytest.mark.parametrize('button', [True, False])
def test_same_plan_is_activated_only_once_without_second_review(runtime, monkeypatch, button):
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    runtime.model.mode = 'energy'
    first = draft(runtime)
    first_info = first.personalization_info
    assert first_info['plan_stage'] == 'draft' and first.tool_result['energy']['can_confirm']
    assert '先试一件事' in first.message and len(first.message) < 480
    before = first_info['energy_plan']
    reviews = len(runtime.model.calls)
    assert reviews and not reports(runtime)
    second = confirm(runtime, first, button=button)
    after = second.personalization_info
    assert after.get('confirmation_status') == 'verified'
    assert after['plan_stage'] == 'confirmed' and after['plan_id'] == first_info['plan_id']
    assert after['energy_plan']['actions'] == before['actions']
    assert after['energy_plan']['created_at'] == before['created_at']
    assert after['constraint_application']['plan_id'] == first_info['plan_id']
    assert after['constraint_application']['run_id'] == after['run']['run_id']
    assert after['llm_reasoner']['mode'] == 'draft_check' and len(runtime.model.calls) == reviews
    assert plan_count(runtime) == 1 and after['html_report_url'] and len(reports(runtime)) == 2
    replay = confirm(runtime, first, button=button)
    assert replay.personalization_info['plan_id'] == first_info['plan_id']
    assert len(reports(runtime)) == 2 and plan_count(runtime) == 1


@pytest.mark.parametrize('mutation', ['amount', 'task', 'ownership', 'missing', 'profile'])
def test_unverifiable_draft_cannot_be_activated(runtime, mutation):
    first = draft(runtime)
    pid = first.personalization_info['plan_id']
    with sqlite3.connect(runtime.directory / 'households.db') as conn:
        raw = json.loads(conn.execute("SELECT plan_json FROM household_plans WHERE plan_id=?", (pid,)).fetchone()[0])
        if mutation == 'amount':
            raw['actions'][0]['estimated_saving_cny'] = 999999
        elif mutation == 'task':
            raw['constraint_application']['task_id'] = 'other-task'
        elif mutation == 'ownership':
            conn.execute("UPDATE household_plans SET user_id='synthetic-b' WHERE plan_id=?", (pid,))
        elif mutation == 'missing':
            conn.execute("DELETE FROM household_plans WHERE plan_id=?", (pid,))
        elif mutation == 'profile':
            manager = runtime.agent.profile_manager
            usage = manager.get_profile('synthetic-a', refresh=True)['behavior_profile']['home_energy_usage']
            usage['monthly_electricity_bill'] = 350
            assert manager.update_profile('synthetic-a', {'behavior_profile': {'home_energy_usage': usage}})
            assert manager.get_profile('synthetic-a', refresh=True)['behavior_profile']['home_energy_usage']['monthly_electricity_bill'] == 350
        conn.execute("UPDATE household_plans SET plan_json=? WHERE plan_id=?", (json.dumps(raw), pid))
    second = confirm(runtime, first)
    assert second.personalization_info['plan_stage'] == 'draft'
    assert second.personalization_info['confirmation_status'] == 'review_required'
    assert second.personalization_info['plan_id'] != pid
    assert not reports(runtime) and '暂未确认' in second.message
    with sqlite3.connect(runtime.directory / 'households.db') as conn:
        assert conn.execute("SELECT count(*) FROM household_plans WHERE status='active'").fetchone()[0] == 0


def test_compare_and_set_rejects_race_without_retiring_current_plan(runtime, monkeypatch):
    from agent.energy import household_store
    first = draft(runtime)
    original = household_store.activate_draft
    def race(user, plan, expected):
        with sqlite3.connect(runtime.directory / 'households.db') as db:
            db.execute("UPDATE household_plans SET status='completed' WHERE plan_id=?", (plan.id,))
            db.execute("""INSERT INTO household_plans(plan_id,user_id,plan_json,created_at,status)
                          VALUES ('other',?,'{}','2026-12-17','active')""", (user,))
        return original(user, plan, expected)
    monkeypatch.setattr(household_store, 'activate_draft', race)
    result = confirm(runtime, first)
    assert result.personalization_info['confirmation_status'] == 'conflict'
    assert '未能确认' in result.message and not reports(runtime)
    with sqlite3.connect(runtime.directory / 'households.db') as db:
        assert db.execute("SELECT plan_id FROM household_plans WHERE status='active'").fetchall() == [('other',)]


def test_behavior_prompt_follows_the_reviewed_first_action(runtime, monkeypatch):
    import agent.behavior_closure as closure
    observed = []
    def record(**kwargs):
        observed.append(kwargs['primary_action_id'])
        return {'enabled': True}
    monkeypatch.setattr(closure, 'select_behavior_scaffold', record)
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    runtime.model.mode = 'energy'
    first = draft(runtime)
    top = first.personalization_info['energy_plan']['actions'][0]['id']
    assert observed == [top]
    confirmed = confirm(runtime, first)
    assert observed == [top, top] and confirmed.personalization_info['today_card']['actions'][0]['id'] == top
