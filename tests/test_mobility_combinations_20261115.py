from copy import deepcopy
import json
from urllib.parse import urlsplit,parse_qs
import pytest

from agent.travel.mobility import scope,apply_eligibility,describe_transit,build_access_options


def base():
    def walk(a,b,d):return {'walking':{'distance':str(d),'duration':'300','steps':[{'distance':str(d),'instruction':'步行接驳','polyline':a+';'+b}]}}
    segments=[{**walk('116,39','116.01,39.01',600),
               'bus':{'buslines':[{'name':'地铁测试线','distance':'8000','duration':'900','polyline':'116.01,39.01;116.09,39.09',
                                  'departure_stop':{'name':'甲站','location':'116.01,39.01'},'arrival_stop':{'name':'乙站','location':'116.09,39.09'}}]}},
              walk('116.09,39.09','116.1,39.1',400)]
    return {'type':'公交+地铁','line':'步行→地铁测试线→步行','distance_km':9,'route_distance_raw_km':9,'duration_min':25,
            'cost_yuan':3,'journey_legs':describe_transit(segments),
            'carbon_kg':.8,'carbon_unit':'kgCO2e','carbon_calculation':{'terms':[
                {'mode':'walk','distance_km':.6,'factor':0,'emission_kg':0},
                {'mode':'metro','distance_km':8,'factor':.1,'emission_kg':.8},
                {'mode':'walk','distance_km':.4,'factor':0,'emission_kg':0}]}}


def cycling(start,end):
    return {'distance_km':.5,'route_distance_raw_km':.5,'duration_min':2,'polyline':start+';'+end,
            'geometry_segments':[start+';'+end],'steps':['真实合成骑行路线']}


@pytest.mark.parametrize('a,b,expected',[('北京市','北京市','local'),('杭州市','宁波市','intercity'),
                                        ('北京市','成都市','cross_province'),('北京市','天津市','cross_province'),
                                        ('未知城市','北京市','unknown'),('',None,'unknown')])
def test_scope_uses_unique_bundled_administration_not_distance(a,b,expected):
    assert scope(a,b)==expected


@pytest.mark.parametrize('mode,eligible',[('all',False),('cycling',True),('walking',True)])
def test_cross_province_default_does_not_replace_explicit_riding_or_walking(mode,eligible):
    routes=[{'type':'骑行'},{'type':'步行'},{'type':'自驾'}]
    apply_eligibility(routes,'cross_province',mode)
    assert routes[0]['recommendation_eligible'] is eligible
    assert routes[1]['recommendation_eligible'] is eligible
    assert routes[2]['recommendation_eligible'] is True


def test_two_real_ends_yield_three_options_without_changing_base_or_ranking():
    original=base();before=deepcopy(original);calls=[]
    def lookup(a,b):calls.append((a,b));return cycling(a,b)
    options=build_access_options(original,lookup)
    assert len(calls)==2 and len(options)==3 and original==before
    assert [r['known_duration_min'] for r in options]==[22,22,19]
    assert all(r['duration_min'] is None and r['distance_km'] is None for r in options)
    assert all(r['cost_yuan'] is None and r['recommendation_eligible'] is False for r in options)
    assert all(r['composition']['bike_availability']=='unknown' for r in options)
    both=options[-1]
    assert both['carbon_kg'] is None and both['known_carbon_kg']==.8
    assert [x['mode'] for x in both['carbon_calculation']['terms']]==['cycling','metro','cycling']
    assert both['carbon_calculation']['distance_residual_km']==0
    assert all(not str(x).startswith('116') for x in both['steps'])


@pytest.mark.parametrize('problem',['missing_station','missing_duration','negative_residual','unavailable','disconnected_geometry','railway'])
def test_invalid_or_incomplete_access_does_not_invent_complete_option(problem):
    data=base();calls=[]
    if problem=='missing_station':
        data['journey_legs'][1]['origin_coord']=None;data['journey_legs'][1]['destination_coord']=None
    elif problem=='bad_join':
        data['journey_legs'][1]['origin_coord']='117,40';data['journey_legs'][1]['destination_coord']='118,41'
    elif problem=='missing_duration':
        data['journey_legs'][0]['duration_min']=None;data['journey_legs'][-1]['duration_min']=None
    elif problem=='negative_residual':data['duration_min']=0
    elif problem=='railway':data['journey_legs'][1]['mode']='rail'
    def lookup(a,b):
        calls.append((a,b));found=cycling(a,b)
        if problem=='unavailable':return None
        if problem=='disconnected_geometry':found['geometry_segments']=['118,41;119,42']
        return found
    assert build_access_options(data,lookup)==[]
    assert len(calls)<=2


def test_composition_eligibility_does_not_get_reset_by_daily_filter():
    options=build_access_options(base(),cycling)
    apply_eligibility(options,'local')
    assert all(not r['recommendation_eligible'] for r in options)


@pytest.fixture
def tool(monkeypatch):
    from agent.tools.extended import TravelPlanningTool
    import agent.travel.mobility as mobility
    monkeypatch.setenv('GAODE_API_KEY','synthetic-no-service')
    monkeypatch.setattr(mobility,'access_enabled',lambda:True)
    monkeypatch.setattr(TravelPlanningTool,'_fetch_weather_at',lambda *a,**k:None)
    calls=[]
    def geocode(self,address,key,city=None,**kw):
        return {'location':'116,39' if address=='北京甲地' else '116.1,39.1','city':'北京市','citycode':'010'}
    monkeypatch.setattr(TravelPlanningTool,'_gaode_geocode',geocode)
    original=base()
    def read(url,attempts=2):
        u=urlsplit(url);q=parse_qs(u.query);calls.append((u.path,attempts,q))
        if 'transit' in u.path:
            a,b=original['journey_legs'][0],original['journey_legs'][-1]
            segments=[{'walking':{'distance':'600','duration':'300','steps':[{'distance':'600','instruction':'步行到甲站','polyline':'116,39;116.01,39.01'}]},
                       'bus':{'buslines':[{'name':'地铁测试线','distance':'8000','duration':'900','polyline':'116.01,39.01;116.09,39.09',
                                          'departure_stop':{'name':'甲站','location':'116.01,39.01'},'arrival_stop':{'name':'乙站','location':'116.09,39.09'}}]}},
                      {'walking':{'distance':'400','duration':'300','steps':[{'distance':'400','instruction':'步行到终点','polyline':'116.09,39.09;116.1,39.1'}]}}]
            return {'status':'1','route':{'transits':[{'distance':'9000','duration':'1500','cost':'3','segments':segments}]}}
        if 'bicycling' in u.path:
            return {'errcode':0,'data':{'paths':[{'distance':'500','duration':'120','steps':[{'instruction':'骑行合成路段','polyline':q['origin'][0]+';'+q['destination'][0]}]}]}}
        return {'status':'1','route':{'paths':[]}}
    monkeypatch.setattr(TravelPlanningTool,'_read_json',staticmethod(read))
    return TravelPlanningTool(),calls


def test_actual_tool_enumerates_three_verified_access_options_with_two_single_attempt_queries(tool):
    value,calls=tool;result=value.execute(origin='北京甲地',destination='北京乙地')
    assert result.success
    options=[r for r in result.data['routes'] if r.get('composition')]
    assert len(options)==3 and not result.data['recommended'].get('composition')
    assert len([c for c in calls if c[0].endswith('bicycling') and c[1]==1])==2
    assert result.data['mobility']['combination_count']==3
    assert result.data['route_scope']=='local'


def test_existing_weights_are_unchanged_and_cross_province_eligibility_is_a_gate(tool,monkeypatch):
    value,_=tool
    def route(*a,**k):return {'origin':'北京','destination':'成都','origin_city':'北京市','destination_city':'成都市',
                              'routes':[{'type':'骑行','distance_km':1,'duration_min':1,'cost_yuan':0,'carbon_kg':0},
                                        {'type':'自驾','distance_km':2,'duration_min':2,'cost_yuan':1,'carbon_kg':1}]}
    monkeypatch.setattr(value,'_gaode_route',route)
    result=value.execute(origin='北京',destination='成都')
    assert result.success and result.data['recommended']['type']=='自驾'
    assert result.data['weights']=={'carbon':.4,'cost':.2,'duration':.2,'weather':.2}
    assert result.data['routes'][0]['recommendation_eligible'] is False


def test_partial_combination_passes_real_route_guard_without_claiming_full_metrics(tool):
    from agent.travel.route_handler import _valid_observations
    from agent.travel.request import parse_travel_request
    value,_=tool;result=value.execute(origin='北京甲地',destination='北京乙地')
    assert _valid_observations(result.data,parse_travel_request('从北京甲地到北京乙地怎么走'))
    assert all(r['duration_min'] is None for r in result.data['routes'] if r.get('composition'))


def test_budget_or_cancel_in_access_lookup_is_not_swallowed():
    from agent.tool_runtime import RuntimeLimit
    calls=[]
    def stopped(a,b):calls.append(1);raise RuntimeLimit('TOOL_CALL_BUDGET','synthetic stop')
    with pytest.raises(RuntimeLimit):build_access_options(base(),stopped)
    assert len(calls)==1
