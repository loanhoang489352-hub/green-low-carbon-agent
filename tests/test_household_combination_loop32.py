"""Combination totals require a joint basis; individual reference values remain."""
import json
from copy import deepcopy
from pathlib import Path
import subprocess
import sqlite3
from types import SimpleNamespace
import io
import time

import pytest

from agent.energy.variants import summarize_actions
from tests.test_agent_stage_tasks_loop11 import runtime

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path,monkeypatch):
    from agent.cache import query_cache
    monkeypatch.setattr(query_cache,'_cache_instance',None)
    monkeypatch.setattr(query_cache,'DATA_DIR',tmp_path)


def action(identity,amount=10.0):
    return {'id':identity,'category':'electricity','title':'合成设备行动','description':'按说明书检查',
        'estimated_saving_cny':amount,'estimated_saving_co2_kg':amount,
        'estimated_saving_kwh':amount,'estimated_saving_water_m3':0.0,
        'estimate_period':'year','estimate_kind':'reference',
        'quantified_fields':['estimated_saving_cny','estimated_saving_co2_kg','estimated_saving_kwh'],
        'difficulty':1,'when_to_do':'随时','source_ref':'appliance:synthetic'}


def test_shared_equipment_actions_do_not_become_a_combined_total():
    actions=[action('ac_temp_up_1c'),action('ac_clean_filter',20)]
    summary=summarize_actions(actions)
    assert summary['annual_saving_cny'] is None and summary['annual_saving_co2_kg'] is None


def test_portal_unknown_combination_does_not_fall_back_to_action_sum():
    source=(ROOT/'web/energy.html').read_text(encoding='utf-8')
    start=source.index('function renderPlanResponse(')
    end=source.index('window.markComplete',start)
    code=source[start:end]
    script='''
const safe = value => String(value == null ? '' : value);
const window = {};
'''+code+'''
const actions=JSON.parse(process.argv[1]);
const result=renderPlanHtml(actions,null,null,{annual_saving_cny:null,annual_saving_co2_kg:null});
if (!result.includes('暂不合计') || result.includes('¥30.0')) throw Error('unknown combination was summed');
process.stdout.write('unknown-total-preserved');
'''
    result=subprocess.run(['node','-e',script,json.dumps([action('ac_temp_up_1c'),action('ac_clean_filter',20)],ensure_ascii=False)],
        capture_output=True,text=True,encoding='utf-8',timeout=10)
    assert result.returncode==0,result.stderr
    assert result.stdout=='unknown-total-preserved'


@pytest.mark.parametrize('kind',['old_multi','contradictory_multi','old_single'])
def test_portal_old_or_contradictory_summary_cannot_restore_a_joint_value(kind):
    source=(ROOT/'web/energy.html').read_text(encoding='utf-8')
    start=source.index('function renderPlanResponse(');end=source.index('window.markComplete',start)
    values=[action('ac_temp_up_1c'),action('ac_clean_filter',20)]
    if kind=='old_single':values=values[:1]
    if kind=='contradictory_multi':
        summary=summarize_actions(values);summary['annual_saving_cny']=30
    else:summary={'action_count':len(values),'annual_saving_cny':30,'annual_saving_co2_kg':60}
    script="const safe=v=>String(v==null?'':v);const state={};\n"+source[start:end]+'''
const input=JSON.parse(process.argv[1]);
const output=renderPlanHtml(input.actions,777777,888888,input.summary);
if (!output.includes('暂不合计') || output.includes('¥30.0')) throw Error('legacy or contradictory summary accepted');
process.stdout.write('legacy-summary-rejected');
'''
    result=subprocess.run(['node','-e',script,json.dumps({'actions':values,'summary':summary},ensure_ascii=False)],
        capture_output=True,text=True,encoding='utf-8',timeout=10)
    assert result.returncode==0,result.stderr
    assert result.stdout=='legacy-summary-rejected'


@pytest.mark.parametrize('amount',[0,13.12345])
def test_portal_valid_single_reference_keeps_true_zero_and_original_precision(amount):
    source=(ROOT/'web/energy.html').read_text(encoding='utf-8')
    start=source.index('function renderPlanResponse(');end=source.index('window.markComplete',start)
    values=[action('ac_temp_up_1c',amount)]
    script="const safe=v=>String(v==null?'':v);\n"+source[start:end]+'''
const input=JSON.parse(process.argv[1]);
const output=renderPlanHtml(input.actions,777777,888888,input.summary);
if (!output.includes('¥'+input.amount.toFixed(1)) || output.includes('777777')) throw Error('single reference was lost');
process.stdout.write('single-reference-preserved');
'''
    result=subprocess.run(['node','-e',script,json.dumps({'actions':values,'summary':summarize_actions(values),'amount':amount},ensure_ascii=False)],
        capture_output=True,text=True,encoding='utf-8',timeout=10)
    assert result.returncode==0,result.stderr
    assert result.stdout=='single-reference-preserved'


@pytest.mark.parametrize('amount',[0,1.23456,None,True,-1,float('nan'),float('inf')])
def test_single_action_keeps_only_a_finite_nonnegative_reference(amount):
    value=action('ac_temp_up_1c',amount);frozen=deepcopy(value)
    result=summarize_actions([value])
    expected=amount if type(amount) in (int,float) and amount>=0 and amount<float('inf') else None
    assert result['annual_saving_cny']==expected
    assert result['combination_assessment']['verified_savings'] is None
    assert value.keys()==frozen.keys()
    for key in ('id','category','title','estimate_period','estimate_kind'):assert value[key]==frozen[key]
    json.dumps(result,allow_nan=False)


@pytest.mark.parametrize('metric',['estimated_saving_cny','estimated_saving_co2_kg','estimated_saving_kwh','estimated_saving_water_m3'])
def test_two_actions_do_not_sum_any_resource_or_monetary_metric(metric):
    from agent.energy.combination import assess_combination
    values=[action('ac_temp_up_1c'),action('ac_clean_filter',20)]
    for value in values:value['quantified_fields']=[metric];value[metric]=3.0
    result=assess_combination(values)['metrics'][metric]
    assert result=={'status':'joint_baseline_unallocated','reference_sum':6.0,'combined_value':None,
        'quantified_count':2,'unknown_count':0}


@pytest.mark.parametrize('change',[{'estimate_period':'month'},{'estimate_kind':'qualitative'},{'quantified_fields':[]}])
def test_original_year_and_known_value_rules_are_used(change):
    value=action('ac_temp_up_1c');value.update(change)
    result=summarize_actions([value])
    # Empty old explicit lists use the original conservative inference contract.
    if change=={'quantified_fields':[]}:
        assert result['annual_saving_cny']==10
    else:
        assert result['annual_saving_cny'] is None and result['quantified_cny_count']==0


def test_multiple_actions_with_only_one_quantified_do_not_promote_partial_to_joint():
    values=[action('ac_temp_up_1c'),action('ac_clean_filter')]
    values[1]['estimate_kind']='qualitative'
    result=summarize_actions(values)
    assert result['annual_saving_cny'] is None and result['independent_action_reference_sum_cny']==10
    assert result['quantified_cny_count']==1 and result['unknown_cny_count']==1


def test_different_devices_do_not_prove_an_allocated_independent_baseline():
    result=summarize_actions([action('washer_full_load'),action('led_replace_incandescent')])
    assessment=result['combination_assessment']
    assert assessment['shared_scopes']==[] and assessment['baseline_status']=='not_allocated'
    assert assessment['joint_model_status']=='not_calibrated' and result['annual_saving_cny'] is None


def test_unknown_and_repeated_id_keep_positions_and_do_not_echo_private_strings():
    values=[action('PRIVATE_SYNTHETIC'),action('ac_temp_up_1c'),action('PRIVATE_SYNTHETIC')]
    result=summarize_actions(values)['combination_assessment']
    assert result['unknown_positions']==[1,3] and result['duplicate_positions']==[1,3]
    assert result['action_count']==3 and 'PRIVATE_SYNTHETIC' not in json.dumps(result)
    assert result['metrics']['estimated_saving_cny']['reference_sum']==30
    assert result['metrics']['estimated_saving_cny']['combined_value'] is None


@pytest.mark.parametrize('ids,scope',[
    (['ac_temp_up_1c','ac_clean_filter'],'space_cooling'),
    (['gas_stove_pot_match','gas_stove_flame_adjust'],'gas_cooking'),
    (['water_low_flow_shower','water_bathing_shorter'],'shower_water'),
    (['water_heater_temp_down','water_bathing_shorter'],'electric_hot_water'),
    (['unplug_standby','washer_full_load'],'standby_unallocated'),
])
def test_existing_scope_clues_explain_potential_overlap_without_effect_coefficients(ids,scope):
    assessment=summarize_actions([action(identity) for identity in ids])['combination_assessment']
    group=next(group for group in assessment['shared_scopes'] if group['scope_id']==scope)
    assert group['positions']==[1,2] and set(group)=={'scope_id','positions','reason'}
    assert 'coefficient' not in json.dumps(assessment)


def test_shower_without_electric_estimate_does_not_invent_heat_source():
    shower=action('water_bathing_shorter');shower['quantified_fields']=['estimated_saving_water_m3']
    assessment=summarize_actions([action('water_heater_temp_down'),shower])['combination_assessment']
    assert not any(group['scope_id']=='electric_hot_water' for group in assessment['shared_scopes'])


def test_overflowed_independent_sum_is_unknown_and_json_finite():
    result=summarize_actions([action('ac_temp_up_1c',1e308),action('ac_clean_filter',1e308)])
    assert result['independent_action_reference_sum_cny'] is None and result['annual_saving_cny'] is None
    json.dumps(result,allow_nan=False)


def make_energy(runtime,command_id='a'*32):
    runtime.model.mode='energy'
    return runtime.agent.chat_enhanced('synthetic-a',
        '我家3人住北京，有空调、冰箱和洗衣机，月电费250元，不用燃气，给我家庭节能方案',
        start_new=True,command_id=command_id)


def test_real_plan_saved_report_command_and_cold_load_rederive_same_combination(runtime):
    from agent.energy.household_store import load_plan
    first=make_energy(runtime);data=first.personalization_info['energy_plan']
    assert len(data['actions'])>1 and data['total_estimated_saving_cny']>0
    assert data['totals_basis']=='legacy_independent_action_reference_sum_not_combined_savings'
    assert data['saving_summary']['annual_saving_cny'] is None
    assert data['saving_summary']['action_count']==len(data['actions'])
    assert '多个行动暂不合计' in first.message
    html=Path(first.personalization_info['html_report_path']).read_text(encoding='utf-8')
    assert '组合金额暂不合计' in html
    with sqlite3.connect(runtime.directory/'households.db') as conn:
        stored=json.loads(conn.execute('SELECT plan_json FROM household_plans WHERE plan_id=?',(data['id'],)).fetchone()[0])
        assert stored==data
        stored['saving_summary']={'annual_saving_cny':99999}
        conn.execute('UPDATE household_plans SET plan_json=? WHERE plan_id=?',(json.dumps(stored),data['id']))
        conn.commit()
    loaded=load_plan(data['id'])
    assert loaded.user_id=='synthetic-a'
    assert loaded.to_dict()['saving_summary']==data['saving_summary']
    counts=len(runtime.model.calls),len(runtime.provider.requests)
    replay=make_energy(runtime)
    assert replay.message==first.message and replay.personalization_info['energy_plan']==data
    assert counts==(len(runtime.model.calls),len(runtime.provider.requests))


def test_weekly_subset_has_its_own_summary_not_full_plan_total(runtime):
    from agent.energy.household_store import load_plan
    from agent.energy.weekly import WeeklyEnergy
    first=make_energy(runtime);data=first.personalization_info['energy_plan']
    plan=load_plan(data['id']);chosen=[plan.actions[0].id]
    assert plan.user_id=='synthetic-a'
    WeeklyEnergy(runtime.directory/'households.db').start('synthetic-a',plan,chosen)
    with sqlite3.connect(runtime.directory/'households.db') as conn:
        snapshot=json.loads(conn.execute('SELECT plan_json FROM energy_weeks WHERE user_id=?',('synthetic-a',)).fetchone()[0])
    assert len(snapshot['actions'])==1 and snapshot['saving_summary']['action_count']==1
    assert snapshot['saving_summary']==summarize_actions(snapshot['actions'])
    assert data['saving_summary']['action_count']>1


@pytest.mark.parametrize('count',[1,2])
def test_report_recomputes_old_or_forged_preaggregated_values(count):
    from agent.energy.variants import build_variant_plans
    from agent.html_reporter import HTMLReporter,_build_savings_rows,build_chart_data
    values=[action('ac_temp_up_1c',0),action('ac_clean_filter',20)][:count]
    data={'id':'synthetic-plan','actions':values,'total_estimated_saving_cny':98765}
    data['variant_plans']=build_variant_plans(data)
    for variant in data['variant_plans'].values():variant['summary']['annual_saving_cny']=98765
    html=HTMLReporter().render_energy_plan(user_id='synthetic-a',profile={'family_size':3,'appliances':['空调']},profile_sources={},plan=data)
    assert '98765' not in html
    rows=_build_savings_rows(values)
    chart=build_chart_data({'easy':values})
    if count==2:
        assert '组合金额暂不合计' in html and all(row['amount'] is None for row in rows)
        assert chart['datasets'][0]['data']==[None,None,None]
    else:
        assert rows[0]['amount']==0 and chart['datasets'][0]['data'][0]==0
        assert '单项参考 ¥0/年' in html


@pytest.mark.parametrize('path',['/api/chat/enhanced','/api/chat/stream-trace','/api/chat/jobs'])
def test_http_transports_preserve_unknown_joint_amount_and_original_saved_text(runtime,monkeypatch,path):
    import llm.user_keys
    import utils.geolocate
    import server.chat_jobs as jobs_module
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    jobs=jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module,'get_chat_job_store',lambda:jobs)
    monkeypatch.setattr(llm.user_keys,'has_key',lambda *a:True)
    monkeypatch.setattr(utils.geolocate,'best_location',lambda **kw:SimpleNamespace(to_dict=lambda:{}))
    registry=RouterRegistry();register_chat_routes(registry);output=[]
    handler=SimpleNamespace(current_user={'user_id':'synthetic-a'},agent=runtime.agent,path=path,headers={},
        client_address=('127.0.0.1',0),wfile=io.BytesIO(),send_response=lambda *a:None,send_header=lambda *a:None,
        end_headers=lambda:None,send_json=lambda value,**kw:output.append(value))
    try:
        registry.find('POST',path).handler(handler,{'message':
            '我家3人住北京，有空调、冰箱和洗衣机，月电费250元，不用燃气，给我家庭节能方案',
            'start_new':True,'command_id':'a'*32})
        if path.endswith('enhanced'):value=output[-1]
        elif path.endswith('stream-trace'):
            stream=handler.wfile.getvalue().decode('utf-8');assert 'event: error' not in stream
            value=json.loads(stream.split('event: done\ndata: ',1)[1].split('\n\n',1)[0])
        else:
            deadline=time.monotonic()+8
            while True:
                polled=jobs.poll('synthetic-a',output[-1]['job_id'])
                if polled['status']!='running':break
                assert time.monotonic()<deadline;time.sleep(.01)
            assert polled['status']=='done';value=polled['result']
        plan=value['personalization']['energy_plan']
        assert plan['saving_summary']['annual_saving_cny'] is None
        assert plan['saving_summary']['combination_assessment']['verified_savings'] is None
        assert '多个行动暂不合计' in value['message']
        entries=runtime.agent.short_term_memory.get_conversation_history(value['conversation_id'])
        assert entries[-1]['content']==value['message']
    finally:jobs.shutdown(wait=True)
