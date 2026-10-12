"""2026-10 内测反馈:「推荐一个最适合我的低碳行动」被误判成家庭节能方案。

工作流 A 的回归测试:新增 daily_action 分类,且补数问卷进行中不再吞掉岔话。
"""
from types import SimpleNamespace

import pytest

from agent.intent import IntentRecognizer
from agent.understanding import DemandInterpreter, advance_state


@pytest.fixture(autouse=True)
def isolated_routing_environment(monkeypatch):
    from agent.skills.profile_mining_skill import ProfileMiningSkill

    monkeypatch.setenv('JEV_ROUTING_MODE', 'off')
    monkeypatch.setenv('LLM_MOCK', 'true')
    monkeypatch.setattr(ProfileMiningSkill, 'execute',
                        lambda *a: SimpleNamespace(success=False, data=None))


@pytest.fixture
def interpreter(monkeypatch):
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    return DemandInterpreter(IntentRecognizer())


@pytest.mark.parametrize('text', [
    '根据我的画像推荐一个最适合我的低碳行动',
    '给我一个今天能做的绿色小行动',
    '推荐一个适合我的低碳小建议',
])
def test_daily_action_is_not_energy_plan(interpreter, text):
    d = interpreter.understand(text)
    assert d.daily_action is True
    assert (d.act, d.intent) == ('advise', 'advice_request')
    assert d.domain == 'general'


def test_daily_action_not_swallowed_by_intake(interpreter):
    """补数问卷进行中:日常小建议必须打断问卷,而不是被当成"补数回答"。"""
    start = '帮我规划家庭节能'
    state = advance_state({}, interpreter.understand(start), start)
    state['energy_intake'] = {'queue': ['family_size'], 'done': []}
    assert state['active_domain'] == 'energy'

    d = interpreter.understand('给我一个今天就能完成的低碳小行动', state)
    assert d.daily_action is True
    assert (d.domain, d.act) == ('general', 'advise')
    assert d.relation == 'interrupt'


def test_intake_still_captures_real_answers(interpreter):
    """守卫不能误伤:真正的补数回答仍然进 intake。"""
    start = '帮我规划家庭节能'
    state = advance_state({}, interpreter.understand(start), start)
    state['energy_intake'] = {'queue': ['family_size'], 'done': []}

    d = interpreter.understand('3个人', state)
    assert d.daily_action is False
    assert (d.domain, d.act) == ('energy', 'update')


@pytest.mark.parametrize('text', [
    '制定家庭节能方案',
    '帮我规划家里如何节电节水',
    '帮我降低电费',
])
def test_plan_requests_still_go_to_energy(interpreter, text):
    d = interpreter.understand(text)
    assert d.daily_action is False
    assert (d.intent, d.act) == ('energy_planning', 'plan')


@pytest.mark.parametrize('text', [
    '垃圾分类算绿色行为吗',
    '绿色出行有什么好处',
])
def test_questions_are_not_daily_action(interpreter, text):
    d = interpreter.understand(text)
    assert d.daily_action is False
