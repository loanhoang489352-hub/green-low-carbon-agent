"""User-visible continuity and provenance. No external model, vector service or real user."""
from concurrent.futures import ThreadPoolExecutor, Future
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from copy import deepcopy
import io
import json
import base64
import sqlite3
import zipfile
import pytest

from tests.test_chat_context_trace import agent
from agent.core import GreenAgent
from agent import turn_memory
from agent.context_compactor import prepare_history, history_metrics
from agent.tools.memory_tools import MemoryRememberTool
from agent.tool_dispatcher import _prepare_arguments
from memory import codex_memory as cm


@pytest.fixture
def writable(tmp_path, monkeypatch):
    monkeypatch.setattr('agent.energy.delegation.get_delegation_level', lambda uid, strict=False: 1)
    svc = cm.CodexMemoryService(db_path=tmp_path / 'cognitive_memory.db')
    monkeypatch.setattr(cm, '_DEFAULT_CODEX_MEMORY', svc)
    return svc


def test_restarted_model_receives_user_memory_and_no_other_account(agent, writable, monkeypatch):
    import llm
    import agent.tool_dispatcher as dispatcher
    sent=[]
    def chat(messages, **kw):
        sent.append(deepcopy(messages))
        return SimpleNamespace(content='依据已有记录回答。', error=None, tool_calls=[])
    monkeypatch.setattr(llm,'get_llm_client', lambda *args,**kw: SimpleNamespace(chat=chat))
    monkeypatch.setattr(dispatcher,'registry_tools_to_openai_format',lambda *args: [])
    agent.dynamic_updater=SimpleNamespace(analyze_message=lambda *args,**kwargs:{})
    user='synthetic_a'
    first=agent.chat_enhanced(user, '请记住我预算6721元',start_new=True)
    assert '已保存到长期记忆' in first.message
    assert first.personalization_info['memory_recall']['recalled_count']==0
    assert len(first.personalization_info['memory_recall']['newly_captured'])==1
    other=cm.CodexMemoryService(db_path=writable.db_path)
    assert len(other.get_overview(user)['episodes'])==1
    monkeypatch.setattr(cm,'_DEFAULT_CODEX_MEMORY',other)
    agent.conversation_store.reset()
    second=agent.chat_enhanced(user,'你还记得我之前的预算吗？',start_new=True)
    assert first.conversation_id!=second.conversation_id
    assert second.personalization_info['memory_recall']['tier0_active']
    assert any('6721' in m['content'] and m['role']=='system' for m in sent[-1])
    assert not any('6721' in m['content'] and m['role']=='user' for m in sent[-1])
    agent.chat_enhanced('synthetic_b','你还记得我之前的预算吗？',start_new=True)
    assert '6721' not in json.dumps(sent[-1])
    entry=other.get_overview(user)['episodes'][0]
    changed=other.correct_item(user,entry['memory_id'],'我预算7800元')
    assert changed
    resumed=agent.chat_enhanced(user,'我上次说过的预算是多少？',start_new=True)
    assert '7800' in json.dumps(sent[-1]) and '6721' not in json.dumps(sent[-1])
    assert other.forget_item(user,changed)
    assert '7800' not in json.dumps(other.recall_for_turn(user,'预算'))
    assert resumed.personalization_info['conversation_commit']['saved']


def test_preview_explicit_turn_makes_no_durable_claim(agent,monkeypatch,tmp_path):
    svc=cm.CodexMemoryService(db_path=tmp_path/'cm.db')
    monkeypatch.setattr(cm,'_DEFAULT_CODEX_MEMORY',svc)
    reply=agent.chat_enhanced('alice','请记住我预算7321元', start_new=True)
    assert '没有长期记忆写入权限' in reply.message
    assert not svc.get_overview('alice')['episodes']


def test_real_side_question_resume_no_intake_consumption(agent,monkeypatch):
    from agent.routing import Demand, advance_state
    from agent.routing.dialogue_act import set_slot_filling
    from agent.core import EnhancedAgentResponse
    cid=agent._manage_conversation('alice',start_new=True)
    state=agent._dialogue_store.load_for_update('alice',cid)
    goal='帮我做家庭节能方案'
    state=advance_state(state,Demand(domain='energy',act='plan',intent='energy_planning',message=goal),goal)
    state['energy_intake']={'queue':['family_size','appliances'],'index':0,'collected':{}}
    state['expected_slot']='family_size'
    agent._dialogue_store.save('alice',cid,state)
    monkeypatch.setattr(agent,'_handle_location_query',lambda *a,**kw:EnhancedAgentResponse(
        message='未提供位置。',conversation_id=cid,intent='location_query'))
    side=agent.chat_enhanced('alice','我现在在哪里',cid)
    snap=agent._dialogue_store.load('alice',cid)
    assert snap.get('active_domain')=='energy' and snap['energy_intake']['index']==0
    assert side.personalization_info['task_stack']['suspended'][0]['domain']=='energy'
    resumed=agent.chat_enhanced('alice','继续',cid)
    assert resumed.personalization_info['task_stack']['active']['domain']=='energy'
    assert '人' in resumed.message and agent._dialogue_store.load('alice',cid)['energy_intake']['index']==0
    assert agent.short_term_memory.get_archived_history(cid,user_id='alice')[-1]['metadata']['personalization']['task_stack']['total_live']==1


def test_budget_restart_concurrency_closed_vocabulary(writable,monkeypatch):
    callers=[writable,cm.CodexMemoryService(db_path=writable.db_path)]
    calls=[]
    class Synchronous:
        def submit(self,fn,*args):
            f=Future()
            f.set_result(fn(*args))
            return f
    monkeypatch.setattr(cm,'_EXECUTOR',Synchronous())
    def chat(messages,**kw):
        calls.append((messages,kw))
        return SimpleNamespace(content='{"indices":[0]}',error=None)
    monkeypatch.setattr('llm.client.get_llm_client',lambda **kw:SimpleNamespace(chat=chat))
    monkeypatch.setattr('llm.user_keys.has_key',lambda uid:True)
    def capture(i):
        callers[i%2].capture_turn_memory(user_id='test-person',conversation_id='abc-cid',
            turn_id=str(i),user_message='私密样本文字13812345678',assistant_message='sk-SYNTHETIC-123456789',
            domain=['energy','travel','energy'][i%3],
            personalization={'plan_stage':'draft','travel_stage':'choosing'})
    for i in range(6):
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(capture,[i]*3))
        assert len(calls)==(i+1)//3
    for messages,kw in calls:
        assert kw['max_tokens']<=800 and kw['max_retries']==0
        assert all(word not in str(messages) for word in ['私密','13812345678','SYNTHETIC','abc-cid','test-person'])
    assert writable.get_overview('test-person')['rollouts'][0]['message_count']==6


def test_archive_old_and_suppressed(writable):
    path=writable.db_path.with_name('short_term.db')
    text='请记住我预算7915元'
    def note(content,days,role='user'):
        return dict(content=content,role=role,timestamp=(datetime.now(timezone.utc)-timedelta(days=days)).isoformat())
    with sqlite3.connect(path) as conn:
        conn.execute('create table conversations(conversation_id,payload)')
        conn.execute('create table conversation_meta(conversation_id,user_id,last_activity)')
        for i,(uid,item) in enumerate([('alice',note(text,179)),('alice',note('我预算888元',181)),
                                      ('bob',note('我预算999元',1)),('alice',note('预算555元',2,'assistant'))]):
            conn.execute('insert into conversations values (?,?)',(i,json.dumps([item])))
            conn.execute('insert into conversation_meta values (?,?,?)',(i,uid,item['timestamp']))
    def lookup():
        return writable.deep_search(user_id='alice',query='预算',partition='archive')['archive_hits']
    assert [r['excerpt'] for r in lookup()]==[text]
    assert '7915' in str(GreenAgent.__new__(GreenAgent)._recall_memories('半年前我说过的预算是多少？','alice'))
    entry=writable.capture_turn_memory(user_id='alice',conversation_id='0',user_message=text)[0]
    assert writable.forget_item('alice',entry['memory_id']) and not lookup()


def test_four_long_answers_do_not_consume_the_user_turns():
    history=[]
    for i in range(10):
        history.extend([dict(role='user',content=('预算限定为4187元' if i==0 else f'问题{i}')),
                        dict(role='assistant',content='很长的说明'*3000+f'尾部{i}')])
    args=dict(query='预算',budget_tokens=4800,keep_turns=6)
    compact=prepare_history(history,**args)
    assert [m['content'] for m in compact if m['role']=='user']==[f'问题{i}' for i in range(4,10)]
    assert '4187' in compact[0]['content'] and '尾部9' in compact[-1]['content']
    assert history_metrics(compact)['estimated_history_tokens']<=4800
    assert prepare_history(compact,**args)==compact


def test_actual_host_tool_binding(writable):
    tool=MemoryRememberTool()
    ctx={'user_id':'alice','delegation_level':1,'_memory_user_message':'请记住我偏好地铁'}
    with pytest.raises(ValueError):
        _prepare_arguments(tool,{'fact':'我偏好地铁','_memory_user_message':'请记住我偏好地铁'},ctx)
    assert not tool.execute(**_prepare_arguments(tool,{'fact':'我偏好公交'},ctx)).success
    assert tool.execute(**_prepare_arguments(tool,{'fact':'我偏好地铁','user_id':'bob'},ctx)).success
    assert not writable.get_overview('bob')['episodes']


def test_ontology_provenance_and_action_guards(monkeypatch):
    monkeypatch.setattr('knowledge.enterprise_ontology.query_ontology_reasoning',lambda *a,**kw:dict(
        backend='local_ontology_fallback',paths=[dict(source_ref='示例',summary='需验证时效',authority_tier='A'),dict(summary='无出处')]))
    assert turn_memory.ontology_evidence('你好',{}) is None
    result=turn_memory.ontology_evidence('本地阶梯电价',{})
    assert len(result['hits'])==1 and result['hits'][0]['evidence_status']=='unverified'
    assert turn_memory.check_action({'type':'travel_route_confirm'}, {},'a','b')
    assert turn_memory.check_action({'type':'energy_confirm','plan_id':'a'},
        {'active_domain':'energy','energy_plan_stage':'draft','energy_plan_id':'b'},'a','b')


def test_vault_export_owner(writable,monkeypatch):
    from server.routers.memory import register_memory_routes
    from server.router import RouterRegistry
    for uid,text in [('alice','我喜欢地铁'),('bob','我偏好公交')]:
        writable.remember_explicit(user_id=uid,fact=text)
    router=RouterRegistry()
    register_memory_routes(router)
    output=[]
    handler=SimpleNamespace(current_user={'user_id':'alice'},path='/api/memory/export-obsidian?format=zip',send_json=output.append)
    router.find('GET','/api/memory/export-obsidian').handler(handler)
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(output[0]['zip_base64']))) as archive:
        summary=archive.read('memory_summary.md').decode()
        assert '我喜欢地铁' in summary and '我偏好公交' not in summary
        assert all('..' not in path and not path.startswith('/') for path in archive.namelist())
