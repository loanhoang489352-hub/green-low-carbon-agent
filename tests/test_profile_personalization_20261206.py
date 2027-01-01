from user_profile import theory_profile as theory
from user_profile.dynamic_updater import DynamicProfileUpdater
from llm.client import build_chat_prompt


def profile(message):
    return theory.merge({}, theory.mine(message), mode='explicit_and_review')[0]


def test_stage_affects_actual_prompt_only_for_matching_confirmed_target():
    p = profile('我骑车通勤目前是准备阶段')
    messages = build_chat_prompt('骑车通勤应该怎么做', user_profile=p)
    assert any('提供具体的准备步骤' in m['content'] for m in messages)
    assert not theory.stage_guidance(p, '家庭节水怎么做')
    pending = profile('我已经坚持骑车通勤成为习惯')
    assert not theory.stage_guidance(pending, '骑车通勤')
    conflict = theory.merge(p, theory.mine('我骑车通勤目前是行动阶段'), mode='explicit_and_review')[0]
    assert not theory.stage_guidance(conflict, '骑车通勤')


def test_preview_does_not_write_learning_or_actions(tmp_path):
    updater = DynamicProfileUpdater(db_path=tmp_path / 'learning.db')
    updater._update_interest_score = lambda *a: (_ for _ in ()).throw(AssertionError('interest persisted'))
    updater._record_action = lambda *a: (_ for _ in ()).throw(AssertionError('action persisted'))
    result = updater.analyze_message('synthetic', '我已经坐地铁上班了', 'general', persist=False)
    assert result['action_reports']

from tests.test_agent_stage_tasks_loop11 import runtime


def test_chat_react_uses_corrected_target_stage(runtime, monkeypatch):
    from user_profile.conversation_facts import apply_explicit_profile_updates
    import agent.tool_dispatcher as dispatcher
    from agent.trace import Trace
    agent = runtime.agent
    apply_explicit_profile_updates(agent.profile_manager, 'synthetic-a', '我骑车通勤目前是准备阶段')
    seen = []
    def capture(messages, *args, **kwargs):
        seen.append(messages)
        return {'success': True, 'content': '已收到', 'tool_calls': []}
    monkeypatch.setattr(dispatcher, 'run_react_loop', capture)
    agent.chat_react('synthetic-a', '骑车通勤有什么建议', 'synthetic-chat', trace=Trace())
    assert any('提供具体的准备步骤' in m['content'] for m in seen[-1])
    assert any('已确认画像数据' in m['content'] for m in seen[-1])
    agent.chat_react('synthetic-b', '骑车通勤有什么建议', 'other-chat', trace=Trace())
    assert not any('提供具体的准备步骤' in m['content'] for m in seen[-1])


def test_corrected_stage_changes_guidance():
    p = profile('我骑车通勤目前是准备阶段')
    event = p['theory_profile']['events'][0]
    p = theory.review(p, event['event_id'], 'correct', p['theory_profile']['revision'], '无意向')
    assert '不施压' in theory.stage_guidance(p, '骑车通勤')
    assert '准备步骤' not in theory.stage_guidance(p, '骑车通勤')
