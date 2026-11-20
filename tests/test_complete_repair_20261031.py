"""Owned candidate resolution, actual household choice effects and safe display history."""
from copy import deepcopy
import json
import urllib.parse
import sqlite3
from types import SimpleNamespace
import pytest

from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat, JsonBody
from tests.test_energy_fast_response import energy_agent
from agent.travel import journey
from agent.travel.selection import selection_demand
from agent.energy.review import apply_review_order
from agent.travel.presentation import presentation_snapshot

def poi(name, identity='p1', city='杭州市', code='330106', kind='风景名胜;旅游景点'):
    return {'id':identity,'name':name,'cityname':city,'adcode':code,'type':kind,'location':'120.15,30.25','address':'公共合成地址'}

class Budget:
    reason=''
    def __init__(self, records): self.records=records
    def request(self,*args): return {'status':'1','pois':deepcopy(self.records)}

@pytest.mark.parametrize('query,canonical', [('西湖博物馆','杭州西湖博物馆总馆'),('断桥','杭州西湖风景名胜区-断桥残雪')])
def test_scoped_known_alias_preserves_formal_name(query,canonical):
    point,status=journey._resolve(query,'杭州','synthetic',Budget([poi(canonical)]))
    assert status=='verified' and point['name']==canonical
    assert point['selection_status']=='normalized_name'

@pytest.mark.parametrize('record', [poi('断桥残雪',city='苏州市',code='320508'),
    poi('断桥残雪停车场'),poi('断桥残雪',kind='交通设施服务;公交站'),
    poi('断桥茶居',kind='餐饮服务;茶艺馆'),poi('断桥残雪碑亭')])
def test_alias_cannot_adopt_wrong_city_or_nearby_facility(record):
    assert journey._resolve('断桥','杭州','synthetic',Budget([record]))[0] is None

def test_museum_main_and_west_remain_explicit_choices():
    records=[poi('苏州博物馆(本馆)','main','苏州市','320508','科教文化服务;博物馆'),
             poi('苏州博物馆西馆','west','苏州市','320505','科教文化服务;博物馆')]
    options=[]
    point,status=journey._resolve('苏州博物馆','苏州','synthetic',Budget(records),alternatives=options)
    assert point is None and status=='ambiguous' and {p['id'] for p in options}=={'main','west'}
    selected,status=journey._resolve('苏州博物馆(本馆)','苏州','synthetic',Budget(records))
    assert status=='verified' and selected['id']=='main'


@pytest.fixture
def choices(itinerary_chat,monkeypatch):
    agent,provider,contexts,_=itinerary_chat
    original=provider.open
    records=[poi('西湖博物馆(总馆)','main'),poi('西湖博物馆(分馆)','branch')]
    def request(req,**kwargs):
        url=urllib.parse.urlsplit(req.full_url);q=urllib.parse.parse_qs(url.query)
        if url.path.endswith('place/text') and q['keywords'][0]=='西湖博物馆':
            return JsonBody({'status':'1','pois':records})
        return original(req,**kwargs)
    monkeypatch.setattr(journey,'urlopen',request)
    first=agent.chat_enhanced('synthetic-a','杭州一日游，必须去西湖博物馆和断桥',start_new=True)
    task=agent._dialogue_store.load('synthetic-a',first.conversation_id)['task_envelopes']['travel']
    action={'type':'travel_place','task_id':task['task_id'],'task_version':task['version'],
            'day':1,'place_index':1,'poi_id':'main'}
    return agent,first,task,action

def test_confirm_candidate_preserves_other_stops_and_obtains_routes(choices):
    agent,first,old,action=choices
    assert first.tool_result['itinerary']['days'][0]['unresolved_places'][0]['candidate_alternatives']
    result=agent.chat_enhanced('synthetic-a','确认第1天第1站：西湖博物馆(总馆)',first.conversation_id,plan_action=action)
    task=agent._dialogue_store.load('synthetic-a',first.conversation_id)['task_envelopes']['travel']
    assert task['task_id']==old['task_id'] and task['version']>old['version']
    assert result.tool_result['generation']=='reuse'
    assert result.tool_result['itinerary']['coverage']['places_verified']==2
    assert result.tool_result['itinerary']['coverage']['legs_verified']==1
    assert result.tool_result['itinerary']['days'][0]['requested_places']==['西湖博物馆','断桥']
    point=result.tool_result['itinerary']['days'][0]['places'][0]
    assert point['id']=='main' and point['selection_status']=='user_confirmed'
    late=agent.chat_enhanced('synthetic-a','确认旧按钮',first.conversation_id,plan_action=action)
    assert '未应用' in late.message
    assert agent._dialogue_store.load('synthetic-a',first.conversation_id)['task_envelopes']['travel']['version']==task['version']

@pytest.mark.parametrize('patch',[{'task_version':0},{'task_id':'other'},{'poi_id':'invented'},{'day':2},{'place_index':2},{'lng':0}])
def test_outdated_or_invented_candidates_cannot_change_state(choices,patch):
    agent,first,task,action=choices
    state=agent._dialogue_store.load('synthetic-a',first.conversation_id)
    with pytest.raises(ValueError):selection_demand(state,{**action,**patch},user_id='synthetic-a',conversation_id=first.conversation_id)
    with pytest.raises(ValueError):selection_demand(state,action,user_id='other',conversation_id=first.conversation_id)

def test_household_cards_and_history_use_same_real_actions(energy_agent):
    result=energy_agent._handle_energy_planning('synthetic-home','家庭节能方案','fixture-chat',None)
    view=result.tool_result['energy'];plan=result.personalization_info['energy_plan']
    assert [a['id'] for a in view['variants']['recommended']['actions']]==[a['id'] for a in plan['actions'][:3]]
    snapshot=presentation_snapshot(result)
    assert snapshot['tool_result']['energy']['variants']['easy']['actions']
    raw=json.dumps(snapshot,ensure_ascii=False)
    assert 'synthetic-home' not in raw and 'profile_snapshot' not in raw and 'html_report_path' not in raw
    assert 'rationale' in snapshot['tool_result']['energy']['variants']['money']

def test_model_review_changes_order_only_with_known_valid_ids(energy_agent):
    from agent.energy.planner import EnergyPlanner
    from agent.energy.personalization import resolve_profile
    profile,_=resolve_profile('fixture',energy_agent.profile_manager.data)
    plan=EnergyPlanner().generate_plan(profile)
    before={a.id:deepcopy(a.to_dict()) for a in plan.actions}
    selected=[a.id for a in reversed(plan.actions[-3:])]
    assert apply_review_order(plan,selected)
    assert [a.id for a in plan.actions[:3]]==selected
    assert {a.id:a.to_dict() for a in plan.actions}==before
    for invalid in [['fake'],selected*2,'bad',[selected[0],selected[0]]]:
        assert not apply_review_order(plan,invalid)

def test_confirmed_family_preference_changes_display_candidates(energy_agent):
    result=energy_agent._handle_energy_planning('fixture','保持舒适优先','fixture-chat',None)
    for variant in result.tool_result['energy']['variants'].values():
        assert not {a['id'] for a in variant['actions']} & {'ac_temp_up_1c','water_bathing_shorter','water_heater_temp_down'}

def test_compact_household_request_is_plan_and_preserves_explicit_residence(chat):
    from agent.routing import Router
    from agent.intent import IntentRecognizer
    from user_profile.conversation_facts import parse_explicit_profile_updates
    text='我家3人住北京，有空调、冰箱、洗衣机和电热水器，月电费250元，不用燃气，给我家庭节能方案'
    demand=Router(IntentRecognizer()).understand(text)
    assert demand.domain=='energy' and demand.act=='plan'
    patch=parse_explicit_profile_updates(text)
    assert patch['basic_info']['region']=='北京' and patch['home_energy_usage']['family_size']==3

def test_model_cannot_copy_old_application_map_claims_into_new_artifact(itinerary_chat):
    agent,_,_,_=itinerary_chat
    class Generator:
        def generate_with_llm(self,*a,**kw):
            return '## 第1天\n- 地点：西湖博物馆 → 断桥\n\n**地图与低碳交通**\n已核验999个地点'
    agent.response_generator=Generator()
    result=agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True)
    assert result.message.count('**地图与低碳交通**')==1 and '999' not in result.message
    task=agent._dialogue_store.load('synthetic-a',result.conversation_id)['task_envelopes']['travel']
    assert all('地图与低碳交通' not in s['text'] for s in task['itinerary']['day_suggestions'].values())

def test_reviewed_order_is_saved_and_shared_by_chat_card_and_report(chat,monkeypatch,tmp_path):
    import paths, llm
    from agent.energy import household_store, weekly
    agent,_=chat
    # Mirror the real startup schema. The older travel fixture deliberately
    # defined a minimal table, without the two plan-persistence columns.
    with sqlite3.connect(paths.HOUSEHOLDS_DB) as conn:
        conn.execute('ALTER TABLE household_plans ADD COLUMN variant_id TEXT')
        conn.execute('ALTER TABLE household_plans ADD COLUMN created_at TEXT')
    monkeypatch.setattr(paths,'REPORTS_DIR',tmp_path/'reports')
    monkeypatch.setattr(weekly.WeeklyEnergy,'exclusions',lambda *a:[])
    monkeypatch.setenv('DEEPSEEK_API_KEY','synthetic-model-key')
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION','true')
    class ReviewClient:
        model='fixture-real'
        def chat(self,messages,**opts):
            return SimpleNamespace(content=json.dumps({'explanation':'优先检查冰箱并清洁空调滤网，兼顾便利和舒适。',
                'selected_action_ids':['fridge_temp_setting','ac_clean_filter'],'confidence':.7},ensure_ascii=False),error=None,model=self.model)
    monkeypatch.setattr(llm,'get_llm_client',lambda *a,**kw:ReviewClient())
    result=agent.chat_enhanced('synthetic-a','我家3人住北京，有空调和冰箱，月电费250元，不用燃气，给我家庭节能方案',start_new=True)
    plan=result.personalization_info['energy_plan']
    assert result.personalization_info['llm_reasoner']['selection_applied']
    stored=household_store.load_plan(plan['id'])
    assert stored is not None and [a.id for a in stored.actions]==[a['id'] for a in plan['actions']]
    assert [a['id'] for a in result.personalization_info['today_card']['actions']]==[a['id'] for a in plan['actions'][:3]]
    assert result.tool_result['energy']['variants']['recommended']['actions'][0]['id']=='fridge_temp_setting'
    assert result.personalization_info['html_report_url']
