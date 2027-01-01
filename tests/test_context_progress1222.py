"""Public synthetic progress questions, spillover guards, and a durable long-session replay."""

from copy import deepcopy

import pytest

from agent.routing import DialogueStateStore
from tests import test_experience_chat_entry_20261028 as chat_fixtures
from tests.test_context1221 import realistic_gap
from tests.test_itinerary_followup_20261029 import decide

chat = chat_fixtures.chat

QUESTIONS = [
    '我已经选了呀',
    '这不是已经选完了吗',
    '请帮我看一下还差什么？',
    '我刚刚不是选好了吗？',
    '我都选了，怎么又让我选？',
    '我已经选完三站了，还缺什么？',
    '我已经选过了，为什么还让我选景点？',
    '第2天不是已经选了吗？',
    '还差哪一步？',
    '下一步呢？',
    '接下来怎么做？',
    '现在还剩哪天没安排？',
    '还需要选哪些地点？',
    '哪一天还没填？',
    '我选的景点还在吗？',
    '现在的行程进度怎么样？',
    '第1天还没安排吗？',
    '已经选择的景点有哪些？',
    '第2天我确认了哪些地点？',
    '到哪一步了？',
    '进度怎么样了？',
    '我还要补什么信息？',
    '是的，继续。',
    '我已经选完了啊。',
]


@pytest.mark.parametrize('text', QUESTIONS)
def test_clarify_progress_in_context(text):
    state = realistic_gap()
    before = deepcopy(state)
    decision = decide(state, text)
    assert decision and decision.rule == 'itinerary_progress'
    assert decision.act == 'clarify' and not decision.itinerary_change
    assert '第1天' in decision.question and '第2天已确认3个地点' in decision.question
    if '有哪些' in text or '确认了哪些' in text:
        assert all(name in decision.question for name in ('西湖', '断桥', '灵隐寺'))
        assert all(value not in decision.question for value in ('synthetic-id', '120.15', '30.26'))
    assert state == before


@pytest.mark.parametrize(
    'text',
    [
        '我已经选了，换个目的地',
        '好了，取消行程',
        '我已确认，帮我支付',
        '已经选完空调了，还差什么？',
        '我同事不是都选了吗？',
        '我刚才说的是电费',
        '接下来去杭州东站',
        '第二天我要改去别处',
        '还剩哪天不用上班？',
        '请帮我看一下电费还差什么？',
        '第3天还没安排吗？',
        '第1天去西湖，接下来怎么坐地铁？',
        '第2天确认付款',
        '我选择的学校有哪些？',
        '为什么让我选单位？',
        '还差几元',
        '好，继续解释节能政策',
        '我没选过，撤销第二天',
        '行程不对，重新规划',
        '下一步，直接订票',
        '继续，第二天改去苏州',
        '帮我核实一下我的住址',
        '去博物馆以后呢？',
        '我不是要你确认',
        '上次的行程进度怎么样？',
        '我之前问的电费呢？',
        '请确认我的酒店订单',
        '明天去哪个景点',
        '第1天第2站怎么改？',
    ],
)
def test_mixed_requests_do_not_fall_into_progress(text):
    decision = decide(realistic_gap(), text)
    assert not decision or decision.rule != 'itinerary_progress'


@pytest.mark.parametrize('change', ['name', 'id', 'city', 'private', 'forged', 'role'])
def test_only_confirmed_corroborated_public_names_are_listed(change):
    state = realistic_gap()
    m = state['task_envelopes']['travel']['itinerary']
    point = deepcopy(m['journey']['days'][1]['places'][0])
    m['journey']['days'][1]['places'][0] = point
    if change == 'private':
        point['name'] = m['confirmed_places']['2']['1']['name'] = '我家12号楼'
    elif change == 'forged':
        point['name'] = m['confirmed_places']['2']['1']['name'] = '大厅[链接](https://example.org)'
    elif change == 'role':
        point['provenance'] = 'assistant_proposal'
    else:
        point[change] = '其他地点'
    answer = decide(state, '第2天我确认了哪些地点？').question
    assert '第1天' in answer and '断桥' in answer
    assert all(s not in answer for s in ('西湖', '其他地点', '12号楼', '链接', 'https://'))


def test_thirty_two_turns_survive_real_history_and_store_reopens(chat, monkeypatch):
    agent, provider = chat
    uid = 'synthetic-a'
    monkeypatch.setenv('AGENT_COMPANY', 'on')
    cid = agent.chat_enhanced(uid, '从上海虹桥站去杭州玩两天', start_new=True).conversation_id
    db = agent._dialogue_store
    state = db.load(uid, cid)
    for key in ('travel_intake', 'dialogue_act', 'expected_slot'):
        state.pop(key, None)
    task = state['task_envelopes']['travel']
    model = realistic_gap()['task_envelopes']['travel']['itinerary']
    model['journey'].update(task_id=task['task_id'], task_version=task['version'])
    task['itinerary'] = model
    db.save(uid, cid, state)
    baseline = db.load(uid, cid)['task_envelopes']['travel']
    for i, text in enumerate(
        QUESTIONS + ['我都选好了', '确认', '继续', '还差哪一步？', '好的', '还差什么？', '是', '下一步']
    ):
        if i % 6 == 0:
            agent._dialogue_store = DialogueStateStore(db.path)
        response = agent.chat_enhanced(uid, text, cid)
        assert response.intent == 'travel_planning', (i, text, response.message)
        assert '第1天' in response.message and '第2天已确认3个地点' in response.message, (
            i,
            text,
            response.message,
        )
        assert response.personalization_info['run']['status'] == 'waiting_user'
        assert DialogueStateStore(db.path).load(uid, cid)['task_envelopes']['travel'] == baseline
    assert not provider.requests
    history = agent.short_term_memory.get_archived_history(cid, user_id=uid)
    assert len(history) >= 66
    assert history[-2]['content'] == '下一步'
