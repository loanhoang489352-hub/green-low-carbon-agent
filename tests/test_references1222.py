"""Context references use synthetic, isolated conversations only."""
from copy import deepcopy
from types import SimpleNamespace
import pytest

from agent.routing.references import resolve
from agent.travel.intake import city_choice, city_reply_demand
from tests.test_central_loop_20261213 import _prepare_general_turn
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_experience1222 import pending
from tests.test_itinerary_journey_20261029 import journey_provider


def pair(question, reply, focus=None):
    return [{'role':'user', 'content':question},
            {'role':'assistant', 'content':reply, 'metadata':{'reference_focus':focus or {}}}]


def lookup(text, pairs, state=None, visible=lambda uid, data:data, uid='u', cid='c'):
    def read(key, *, user_id):
        if key != 'c' or user_id != 'u':
            raise LookupError()
        return pairs
    memory = SimpleNamespace(get_archived_history=read)
    return resolve(state or {}, text, memory, user_id=uid, conversation_id=cid, visible=visible)


@pytest.mark.parametrize('text, expected', [
    ('它怎么省电？', '冰箱怎么省电？'), ('它一天耗电多少', '冰箱一天耗电多少？'),
    ('那它的工作原理呢？', '冰箱的工作原理呢？'), ('这个设备是否需要除霜？', '冰箱是否需要除霜？')])
def test_single_public_topic_is_the_only_history_material_in_a_query(text, expected):
    prior = 19 * pair('空调有什么用途', '空调说明') + pair('冰箱耗电吗，合成隐私内容', '冰箱能耗因使用场景不同而异。')
    result = lookup(text, prior)
    assert result.kind == 'topic' and result.query == expected
    assert '隐私' not in result.query
    assert lookup(text, prior, uid='another').waiting
    assert lookup(text, prior, cid='another').waiting
    assert lookup(text, prior, visible=lambda uid,h:h[:-2]).waiting
    assert lookup(text, prior + pair('你好', '你好！')).waiting
    assert lookup(text, pair('这个怎么样', '冰箱。')).waiting


@pytest.mark.parametrize('text,subject', [('前者','空调'), ('第二个','冰箱'), ('2','冰箱'), ('后者','冰箱'), ('洗衣机','洗衣机')])
def test_ambiguous_answer_reuses_question_only_after_explicit_choice(text, subject):
    history = pair('空调和冰箱哪个更耗电？', '两者使用时间不同。')
    first = lookup('它怎么省电？', history)
    assert first.waiting and first.kind == 'clarify' and not first.query
    assert '1. 空调' in first.answer and '2. 冰箱' in first.answer
    history += pair('它怎么省电？', first.answer, first.focus)
    reply = lookup(text, history)
    assert reply.query == subject + '怎么省电？'
    assert not lookup('取消', history)
    assert not lookup('2', history + pair('我们去哪里', '请补充地点。'))


@pytest.mark.parametrize('text', ['选它','删掉它','把它换成西湖','请把它改为灵隐寺','换掉它','把这个方案取消','确认它','就选它吧'])
def test_no_deictic_write_or_selection(text):
    result = lookup(text, pair('我想去南京','请补充起点。'))
    assert result.waiting and not result.query and '未改动' in result.answer


@pytest.mark.parametrize('text', ['怎么用空调','它们和空调哪个更省电','不要记住它','如果我选它呢',
                                 '第2天去西湖','取消当前任务','去北京南站','我选第二个','这站换成雷峰塔'])
def test_other_requests_remain_in_their_own_paths(text):
    assert not lookup(text, pair('空调怎么用','空调说明。'))


def test_stale_wrong_owner_or_unverified_point_is_never_resolved(pending):
    state = {'active_domain':'travel', 'task_envelopes':{'travel':pending}}
    start = lookup('第一天第一站在哪里？', [], state)
    assert start.kind == 'stop' and '西湖' in start.answer
    history = pair('第一天第一站在哪里？', start.answer, start.focus)
    followup = lookup('那它建议玩多久', history, state)
    assert followup.kind == 'stop' and '90 分钟' in followup.answer
    for case in ('version','owner','different_trip','paused','consent','id','hidden','slot','day','malformed'):
        clone = deepcopy(state)
        task = clone['task_envelopes']['travel']
        edited = deepcopy(history)
        anchor = edited[-1]['metadata']['reference_focus']
        if case == 'version': task['version'] += 1
        if case == 'owner': task['user_id'] = 'another'
        if case == 'different_trip': anchor['task_id'] = 'new-task'
        if case == 'paused': task['status'] = 'paused'
        if case == 'consent': task['itinerary']['confirmed_places'] = {}
        if case == 'id': task['itinerary']['confirmed_places']['1']['1']['id'] = 'different'
        if case == 'hidden': edited = []
        if case == 'slot': anchor['slot'] = True
        if case == 'day': anchor['day'] = 99
        if case == 'malformed': anchor['version'] = True
        reply = lookup('它建议玩多久？', edited, clone)
        assert reply.waiting and '西湖' not in reply.answer and '90' not in reply.answer, case
    assert not lookup('它要多久？', history, state, visible=lambda uid,h:[]).query


def test_knowledge_entry_rewrite_reaches_retrieval_and_answer_but_not_stored_user_text(chat, monkeypatch):
    agent, provider = chat
    calls = []
    _prepare_general_turn(agent, monkeypatch, calls)
    monkeypatch.setenv('GREEN_AGENT_LOOP_DECIDER','rules')
    monkeypatch.setenv('API_KEY','test-only-placeholder')
    uid = 'synthetic-a'
    def compose(question, *args, **kwargs):
        calls.append(('compose',question))
        return {'message': '冰箱和空调的耗电量各有不同。' if '和' in question else '冰箱可以适度调整温度。',
                'cacheable':False, 'suggestions':[]}
    agent._generate_personalized_response = compose
    agent.use_llm = False  # first turn uses the local compose stub
    opening = agent.chat_enhanced(uid,'空调和冰箱哪个更耗电？', start_new=True)
    agent.use_llm = True
    cid = opening.conversation_id
    calls.clear()
    first = agent.chat_enhanced(uid,'它怎么省电？',cid)
    assert first.personalization_info['run']['status'] == 'waiting_user'
    assert '空调' in first.message and '冰箱' in first.message and not calls
    second = agent.chat_enhanced(uid,'后者',cid)
    assert second.personalization_info['understanding']['rule'] == 'topic_reference'
    assert ('compose','冰箱怎么省电？') in calls
    assert any(step[:2] == ('knowledge','冰箱怎么省电？') for step in calls)
    assert not any(step[1]=='它怎么省电？' for step in calls if len(step)>1)
    third = agent.chat_enhanced(uid,'它一天耗电多少？',cid)
    assert third.personalization_info['understanding']['rule'] == 'topic_reference'
    assert ('compose','冰箱一天耗电多少？') in calls
    archive = agent.short_term_memory.get_archived_history(cid,user_id=uid)
    assert [row['content'] for row in archive if row['role']=='user'][-3:] == ['它怎么省电？','后者','它一天耗电多少？']
    assert not provider.requests


@pytest.mark.parametrize('text', ['两天','2 天','玩两天','游玩3天'])
def test_city_then_duration_enters_intake_and_preserves_user_words(chat, monkeypatch, text):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO','true')
    agent, provider = chat
    uid = 'synthetic-a'
    first = agent.chat_enhanced(uid,'我要去南京',start_new=True, user_city='北京')
    cid = first.conversation_id
    assert '出发站' in first.message and not first.tool_result
    assert first.personalization_info['run']['status'] == 'waiting_user'
    saved = agent._dialogue_store.load(uid,cid)
    assert saved['pending_city_choice']['city'] == '南京'
    for wrong in ('我不去了','去上海','明天','如果两天呢','1','开会两天','2天后','十天前','2天？','91天','0天','取消','去北京南站','不要北京南站'):
        assert city_reply_demand(saved, wrong, user_id=uid, conversation_id=cid) is None
    assert city_reply_demand(saved,'2天',user_id='other',conversation_id=cid) is None
    assert city_reply_demand(saved,'2天',user_id=uid,conversation_id='other') is None
    changed = deepcopy(saved)
    changed['pending_city_choice']['version'] += 1
    assert city_reply_demand(changed,'2天',user_id=uid,conversation_id=cid) is None
    task = saved['task_envelopes']['travel']
    valid = {'source':'user_selected','lat':39.91,'lng':116.39,'coordinate_system':'gcj02'}
    assert city_choice(task,task['request_state'],'我要去南京', valid) is None
    assert city_choice(task,task['request_state'],'开车去南京', {}) is None
    reply = agent.chat_enhanced(uid,text,cid,user_city='北京')
    assert '哪天出发' in reply.message, reply.message
    updated = agent._dialogue_store.load(uid,cid)
    assert 'pending_city_choice' not in updated
    req = updated['task_envelopes']['travel']['request_state']
    assert req['city']=='南京' and req['days']==(3 if '3' in text else 2)
    assert not provider.requests
    assert agent.short_term_memory.get_archived_history(cid,user_id=uid)[-2]['content'] == text


@pytest.mark.parametrize('text', ['北京南站','从北京南站出发'])
def test_city_then_station_keeps_route_path(chat, monkeypatch, text):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO','true')
    agent, provider = chat
    first = agent.chat_enhanced('synthetic-a','我要去南京',start_new=True,user_city='北京')
    cid = first.conversation_id
    second = agent.chat_enhanced('synthetic-a',text,cid,user_city='北京')
    state = agent._dialogue_store.load('synthetic-a',cid)
    assert not state.get('travel_intake') and 'pending_city_choice' not in state
    req = state['task_envelopes']['travel']['request_state']
    assert req['origin']=='北京南站' and req['destination']=='南京' and req['kind']=='route'
    assert second.tool_result['request_kind']=='route'


def test_named_correction_and_retraction_do_not_replay_old_subject():
    records = pair('冰箱怎么用？', '冰箱说明。')
    single = lookup('它一天耗电多少？',records)
    records += pair('它一天耗电多少？', '冰箱耗电举例。',single.focus)
    fix = lookup('不是冰箱，是空调。', records)
    assert fix.query == '空调一天耗电多少？'
    assert lookup('我指的是空调',records) == fix
    assert lookup('不是洗衣机，是空调',records) is None
    assert lookup('它怎么省电？', records, visible=lambda u,h:h[-2:]).waiting
    assert lookup('它怎么省电？', records[:-2] + pair('取消空调分析', '已取消。')).waiting
    assert lookup('它怎么省电？', pair('有两台空调','合成答复')).waiting
    assert lookup('前者怎么省电？', pair('空调和冰箱的差异','冰箱和空调说明')).waiting


def test_ordered_pointer_matches_public_user_concepts_only():
    source = pair('电风扇和空调的区别','电风扇和空调有区别。')
    assert lookup('后者怎么省电？',source).query == '空调怎么省电？'
    assert lookup('前者怎么省电？',source).query == '电风扇怎么省电？'
    assert lookup('它的能耗是多少？', source).waiting
    assert lookup('它的能耗是多少？',source + pair('不要再讨论空调了','好的。')).waiting


def test_named_followup_and_structured_context_only(pending):
    state = {'active_domain':'travel', 'task_envelopes':{'travel':pending}}
    named = lookup('西湖在哪里', [], state)
    assert named.kind == 'stop' and '西湖' in named.answer
    assert lookup('陌生地点在哪里', [], state) is None
    indirect = lookup('它建议停留多久？',pair('西湖在哪里', named.answer, named.focus),state)
    assert '90 分钟' in indirect.answer
    assert lookup('它在哪里',pair('西湖在哪里',named.answer,named.focus)+pair('聊别的吧','好的。'),state).waiting
    assert lookup('它在哪里',pair('西湖在哪里',named.answer,named.focus),state,uid='stranger').waiting


def test_city_prompt_is_not_reused_after_unrelated_or_withdrawn_turn(chat, monkeypatch):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO','true')
    agent,_=chat
    cid = agent.chat_enhanced('synthetic-a','我要去南京',user_city='北京',start_new=True).conversation_id
    saved = agent._dialogue_store.load('synthetic-a',cid)
    def apply(context):
        return city_reply_demand(context,'2天',user_id='synthetic-a',conversation_id=cid)
    assert apply(saved).rule == 'itinerary_request'
    assert apply(dict(saved,recent=[])) is None
    assert apply(dict(saved,recent=saved['recent']+pair('你好','你好。'))) is None

