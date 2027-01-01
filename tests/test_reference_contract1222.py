"""Post-build reference contracts. Use the real public chat and durable history paths."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from agent.routing import DialogueStateStore
from agent.routing.references import resolve
from memory.short_term import ShortTermMemory
from tests.test_chat_context_trace import agent
from tests.test_route_confirm_20261220 import prepare
from tests.test_central_loop_20261213 import _prepare_general_turn
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_experience1222 import pending
from tests.test_itinerary_journey_20261029 import journey_provider


def confirm(agent, monkeypatch):
    cid, key = prepare(agent,monkeypatch)
    first = agent.chat_enhanced('alice','它要多久？',cid)
    assert first.personalization_info['run']['status']=='waiting_user'
    assert '路线' in first.message and '92' not in first.message and '65' not in first.message
    out=agent.chat_enhanced('alice','确认出发',cid,
        plan_action={'type':'travel_route_confirm','mode':'公交+地铁','choice_id':key})
    assert out.tool_result and out.tool_result['confirmed_choice_id']==key
    return cid, key


def test_route_exact_choice_survives_restart_and_a_chain_of_queries(agent,monkeypatch):
    cid,key=confirm(agent,monkeypatch)
    state = agent._dialogue_store.load('alice',cid)
    for i,(ask,expected) in enumerate([('它要多久？', '92'),('那它要多少钱？','4.0'),('这条路线的距离是多少','8.2'),('它的碳排放是多少','0.28')]):
        agent.short_term_memory=ShortTermMemory(db_path=agent.short_term_memory.db_path)
        agent._dialogue_store=DialogueStateStore(agent._dialogue_store.path)
        out=agent.chat_enhanced('alice',ask,cid)
        assert out.personalization_info['understanding']['rule']=='reference_route', (ask,out.message)
        assert expected in out.message and '公交+地铁' in out.message
        assert out.personalization_info['run']['status']=='done'
        assert not out.tool_result
        assert agent._dialogue_store.load('alice',cid)==state
    history=agent.short_term_memory.get_archived_history(cid,user_id='alice')
    assert history[-2]['content']=='它的碳排放是多少'
    stale=agent.chat_enhanced('alice','它要多久？',start_new=True)
    assert stale.personalization_info['run']['status']=='waiting_user'
    assert '92' not in stale.message and '公交+地铁' not in stale.message


@pytest.mark.parametrize('case', ['tamper','duplicate','withdrawn','private','different','not_confirmed','missing','removed','changed_choice'])
def test_route_anchor_rejects_invalid_sources(agent,monkeypatch,case):
    cid,key=confirm(agent,monkeypatch)
    history=deepcopy(agent.short_term_memory.get_archived_history(cid,user_id='alice'))
    snapshot=history[-1]['metadata']['presentation']
    tool=snapshot['tool_result']
    selected=next(r for r in tool['routes'] if r.get('choice_id')==key)
    if case=='tamper': tool['confirmed_choice_id']='b'*32
    if case=='duplicate': tool['routes'].append(deepcopy(selected))
    if case=='private': snapshot['presentation_status']='omitted_private_location'
    if case=='different': tool['confirmed_route']='另一种方式'
    if case=='not_confirmed': tool['travel_stage']='choosing'
    if case=='missing': tool.pop('recommended')
    if case=='removed': history.clear()
    if case=='changed_choice': tool['recommended']['choice_id']='a'*32
    memory=SimpleNamespace(get_archived_history=lambda *a,**k:history)
    reply=resolve({},'它要多久',memory,user_id='alice',conversation_id=cid,
                  visible=lambda u,h:h[:-2] if case=='withdrawn' else h)
    assert reply.waiting and '92' not in reply.answer and '公交+地铁' not in reply.answer


def test_thirty_six_turns_do_not_change_or_inherit_choices(chat, pending, monkeypatch):
    agent, provider = chat
    uid='synthetic-a'
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO','true')
    cid=agent.chat_enhanced(uid,'从上海虹桥站去杭州玩两天',start_new=True).conversation_id
    db = agent._dialogue_store
    state = db.load(uid, cid)
    for k in ('travel_intake','dialogue_act','expected_slot'):
        state.pop(k,None)
    task=state['task_envelopes']['travel']
    task['itinerary']=pending['itinerary']
    task['itinerary']['journey'].update(task_id=task['task_id'],task_version=task['version'])
    db.save(uid,cid,state)
    baseline=db.load(uid,cid)['task_envelopes']['travel']
    agent._handle_travel_planning=lambda *a,**kw: pytest.fail('view triggered a replan')
    questions=[('第一天第一站在哪里','西湖'),('那它建议玩多久？','90 分钟'),('它叫什么名字？','西湖'),
               ('它的地址是什么？','西湖'),('它要玩多久','90 分钟'),('把它换成别的地点','未改动')]
    for n,(text,want) in enumerate(questions*6):
        if n%4==0:
            agent._dialogue_store=DialogueStateStore(db.path)
            agent.short_term_memory=ShortTermMemory(db_path=agent.short_term_memory.db_path)
        ans=agent.chat_enhanced(uid,text,cid)
        assert want in ans.message,(n,text,ans.message)
        assert ans.personalization_info['run']['status']==('waiting_user' if want=='未改动' else 'done')
        assert db.load(uid,cid)['task_envelopes']['travel']==baseline
    assert not provider.requests
    assert len(agent.short_term_memory.get_archived_history(cid,user_id=uid))>=74
    second=agent.chat_enhanced('synthetic-b','它建议玩多久',start_new=True)
    assert second.personalization_info['run']['status']=='waiting_user'
    assert '西湖' not in second.message and '90' not in second.message


def test_public_word_rewrite_corrected_in_next_live_turn(chat,monkeypatch):
    a,provider=chat
    seen=[]
    _prepare_general_turn(a,monkeypatch,seen)
    monkeypatch.setenv('GREEN_AGENT_LOOP_DECIDER','rules')
    monkeypatch.setenv('API_KEY','synthetic-offline-only')
    a.use_llm=False
    def compose(question,*args,**kw):
        seen.append(('composed',question))
        return {'message':('冰箱' if '冰箱' in question else '空调')+'合成答复。','cacheable':False,'suggestions':[]}
    a._generate_personalized_response=compose
    uid='synthetic-a'
    cid=a.chat_enhanced(uid,'冰箱怎么省电？',start_new=True).conversation_id
    seen.clear()
    for text,query in [('它一天耗电多少？','冰箱一天耗电多少？'),('不是冰箱，是空调','空调一天耗电多少？'),('它怎么省电？','空调怎么省电？')]:
        out=a.chat_enhanced(uid,text,cid)
        assert out.personalization_info['understanding']['rule']=='topic_reference'
        assert ('composed',query) in seen and ('knowledge',query,5) in seen
        seen.clear()
    assert not provider.requests

