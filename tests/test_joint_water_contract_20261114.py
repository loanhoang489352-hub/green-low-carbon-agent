from copy import deepcopy
import math
import pytest
from agent.energy.joint_water import evaluate_shower_joint_effect


def inputs():
    common={'schema_version':1,'baseline_id':'baseline-1','baseline_revision':1,
        'instance_id':'shower-1','period_start':'2026-11-01','period_end':'2026-11-08',
        'household_shower_count':100,
        'input_units':{'flow':'L/min','duration':'min','count':'household_events'}}
    baseline={**deepcopy(common),'end_use':'shower_water','population_scope':'household_total',
        'flow_lpm_before':9,'minutes_before':8}
    intervention={**deepcopy(common),'intervention_id':'intervention-1','flow_lpm_after':6,
        'minutes_after':7,'effect_refs':[{'effect_id':'flow-1','kind':'flow'},
                                       {'effect_id':'duration-1','kind':'duration'}]}
    for obj,names in [(baseline,('flow_lpm_before','minutes_before','household_shower_count')),
                      (intervention,('flow_lpm_after','minutes_after','household_shower_count'))]:
        obj['input_evidence']={n:{'source_ref':'synthetic:'+n,'source_kind':'scenario',
            'observed_on':'2026-11-01','state':'active'} for n in names}
    return baseline,intervention,{'plan_id':'plan-1','artifact_version':1}


def test_joint_not_independent_sum_and_no_input_mutation():
    args=inputs();before=deepcopy(args);r=evaluate_shower_joint_effect(*args)
    assert args==before
    v=r['metrics']['water_m3'];assert v=={'before_value':7.2,'after_value':4.2,
        'combined_saving':3.0,'independent_reference_sum':pytest.approx(3.3),
        'overlap_amount':pytest.approx(.3),'unit':'m3'}
    assert r['verified_savings'] is None
    assert all(r['metrics'][k] is None for k in ('kwh','carbon_kg','cost_cny','net_cost_cny'))


@pytest.mark.parametrize('q,t,n,expected',[(9,8,100,0),(6,8,100,2.4),(9,7,100,.9),
    (6,7,0,0),(0,7,100,7.2),(6,0,100,7.2),(12,8,100,-2.4)])
def test_boundaries_and_explicit_rebound(q,t,n,expected):
    b,i,p=inputs();i.update(flow_lpm_after=q,minutes_after=t,household_shower_count=n)
    b['household_shower_count']=n;r=evaluate_shower_joint_effect(b,i,p)
    assert r['metrics']['water_m3']['combined_saving']==pytest.approx(expected)
    assert r['status']==('estimated_increase' if expected<0 else 'estimated_from_explicit_inputs')


@pytest.mark.parametrize('bad',[True,-1,float('nan'),float('inf'),'6',None,{},10**1000])
def test_numeric_rejections_never_become_zero(bad):
    b,i,p=inputs();i['flow_lpm_after']=bad;r=evaluate_shower_joint_effect(b,i,p)
    assert r['status']==('unknown' if bad is None else 'rejected')
    assert r['metrics']['water_m3'] is None


@pytest.mark.parametrize('field,value',[('baseline_id','other'),('baseline_revision',2),
    ('instance_id','other'),('period_start','2026-11-02'),('period_end','2026-11-09'),
    ('input_units',{'flow':'m3/h','duration':'min','count':'household_events'})])
def test_incompatible_bindings_and_units_rejected(field,value):
    b,i,p=inputs();i[field]=value;assert evaluate_shower_joint_effect(b,i,p)['status']=='rejected'


@pytest.mark.parametrize('field',['flow_lpm_before','period_start','baseline_revision','input_evidence'])
def test_required_missing_is_unknown(field):
    b,i,p=inputs();del b[field];r=evaluate_shower_joint_effect(b,i,p)
    assert r['status']=='unknown' and r['metrics']['water_m3'] is None


@pytest.mark.parametrize('n',[True,3.5,-1,'100'])
def test_count_requires_nonnegative_whole_household_events(n):
    b,i,p=inputs();b['household_shower_count']=i['household_shower_count']=n
    assert evaluate_shower_joint_effect(b,i,p)['status']=='rejected'


def test_count_change_outside_same_activity_model():
    b,i,p=inputs();i['household_shower_count']=99;r=evaluate_shower_joint_effect(b,i,p)
    assert r['status']=='unknown' and r['unknown_reasons']==['frequency_changed_requires_other_model']


def test_integer_event_identity_is_not_rounded_before_comparison():
    b,i,p=inputs();b['household_shower_count']=2**53
    i['household_shower_count']=2**53+1
    r=evaluate_shower_joint_effect(b,i,p)
    assert r['status']=='unknown'
    assert r['unknown_reasons']==['frequency_changed_requires_other_model']
    assert r['metrics']['water_m3'] is None


@pytest.mark.parametrize('variant',['same_id','same_kind','unbound_change','missing_source','revoked',
                                     'bad_source_kind','invalid_date','empty_period','overflow'])
def test_anomalies_fail_closed(variant):
    b,i,p=inputs()
    if variant=='same_id':i['effect_refs'][1]['effect_id']=i['effect_refs'][0]['effect_id']
    elif variant=='same_kind':i['effect_refs'][1]['kind']='flow'
    elif variant=='unbound_change':i['effect_refs']=i['effect_refs'][:1]
    elif variant=='missing_source':del i['input_evidence']['minutes_after']
    elif variant=='revoked':b['input_evidence']['flow_lpm_before']['state']='revoked'
    elif variant=='bad_source_kind':b['input_evidence']['flow_lpm_before']['source_kind']=['measured']
    elif variant=='invalid_date':b['period_start']=i['period_start']='2026-02-30'
    elif variant=='empty_period':b['period_end']=i['period_end']=b['period_start']
    elif variant=='overflow':b['flow_lpm_before']=b['minutes_before']=1e308
    r=evaluate_shower_joint_effect(b,i,p)
    assert r['status'] in ('unknown','rejected') and r['metrics']['water_m3'] is None


def test_effect_order_and_untrusted_extras_do_not_change_or_leak():
    b,i,p=inputs();r=evaluate_shower_joint_effect(b,i,p)
    i['effect_refs'].reverse();i['private_note']='private-secret';p['private_note']='private-secret'
    import json
    other=evaluate_shower_joint_effect(b,i,p)
    assert r==other and 'private-secret' not in json.dumps(other)


@pytest.mark.parametrize('bad', [None,[],True])
def test_bad_objects_are_fixed_rejection(bad):
    b,i,p=inputs();assert evaluate_shower_joint_effect(b,bad,p)['unknown_reasons']==['invalid_object']


def test_overlapping_inputs_respect_conservation_over_small_grid():
    for q0 in (0,2.5,9):
        for t0 in (0,3.5,8):
            for ratio in (0,.5,1):
                b,i,p=inputs();b.update(flow_lpm_before=q0,minutes_before=t0)
                i.update(flow_lpm_after=q0*ratio,minutes_after=t0*ratio)
                v=evaluate_shower_joint_effect(b,i,p)['metrics']['water_m3']
                assert 0<=v['combined_saving']<=v['before_value']
                assert v['independent_reference_sum']-v['overlap_amount']==pytest.approx(v['combined_saving'])


@pytest.mark.parametrize('index,field',[(0,k) for k in inputs()[0]]+
    [(1,k) for k in inputs()[1]]+[(2,k) for k in inputs()[2]])
def test_every_required_field_missing_is_unknown(index,field):
    args=list(inputs());del args[index][field]
    r=evaluate_shower_joint_effect(*args)
    assert r['status']=='unknown' and r['metrics']['water_m3'] is None


@pytest.mark.parametrize('index,field,bad',[(0,'schema_version',True),
    (1,'schema_version',2),(0,'baseline_revision',True),(2,'artifact_version',0),
    (2,'plan_id','private address here'),(1,'intervention_id',''),
    (0,'population_scope','per_person'),(0,'end_use','whole_household'),
    (0,'period_start',{}),(1,'effect_refs',[]),(1,'effect_refs',{}),
    (0,'input_evidence',[]),(1,'input_units',{})])
def test_schema_and_binding_shape_cannot_be_silently_coerced(index,field,bad):
    args=list(inputs());args[index][field]=bad
    r=evaluate_shower_joint_effect(*args)
    assert r['status']=='rejected' and r['metrics']['water_m3'] is None


def test_revision_and_revocation_require_recomputation_without_cache_or_aliases():
    b,i,p=inputs();old=evaluate_shower_joint_effect(b,i,p)
    b['baseline_revision']=i['baseline_revision']=2
    p['artifact_version']=2;i['flow_lpm_after']=5
    new=evaluate_shower_joint_effect(b,i,p)
    assert old['baseline_revision']==1 and new['baseline_revision']==2
    assert new['metrics']['water_m3']['combined_saving']==pytest.approx(3.7)
    new['effect_refs'][0]['effect_id']='changed-output'
    new['input_evidence_refs'][0]['source_ref']='changed-output'
    assert evaluate_shower_joint_effect(b,i,p)['effect_refs']==old['effect_refs']
    b['input_evidence']['minutes_before']['state']='revoked'
    assert evaluate_shower_joint_effect(b,i,p)['metrics']['water_m3'] is None
    assert old['metrics']['water_m3']['combined_saving']==3
