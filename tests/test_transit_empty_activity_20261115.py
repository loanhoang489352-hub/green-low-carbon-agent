"""Empty provider placeholders must not invent rail rides or suppress bus estimates."""
from copy import deepcopy
import pytest
from agent.tools.extended import TravelPlanningTool
from agent.travel.carbon import transit_carbon_segments, assess_route_carbon

EMPTY_RAIL = {'id': [], 'name': [], 'trip': [], 'distance': [], 'type': [],
              'departure_stop': {'id': [], 'name': [], 'location': []},
              'arrival_stop': {'name': []}, 'via_stops': [], 'spaces': []}


def fixture(rail=None):
    return [{'walking': {'distance': '1000'},
             'bus': {'buslines': [{'name': '合成地铁1号线', 'type': '地铁线路', 'distance': '7000',
                                  'departure_stop': {'name': '合成甲站'}, 'arrival_stop': {'name': '合成乙站'},
                                  'polyline': '116.4,39.9;116.41,39.91'}]},
             'railway': deepcopy(EMPTY_RAIL if rail is None else rail),
             'taxi': {'origin': [], 'destination': [], 'distance': [], 'duration': []}}]


def test_empty_rail_and_taxi_do_not_poison_known_metro_calculation():
    raw=fixture();before=deepcopy(raw)
    parts=transit_carbon_segments(raw)
    assert parts == [{'mode':'walk','distance_km':1.0}, {'mode':'metro','distance_km':7.0}]
    result=assess_route_carbon('公交+地铁',8,'北京',parts)
    assert result['carbon_status']=='estimated_scenario'
    assert result['carbon_kg']==pytest.approx(7*.04314,abs=.00005)
    assert 'Σ' in result['carbon_formula']
    assert raw==before


@pytest.mark.parametrize('empty',[{}, [], None, {'name':[], 'id':[]}, {'departure_stop':{'name':[]}}, {'name':'  '}])
def test_normalizer_removes_recursive_empty_placeholder(empty):
    parts=TravelPlanningTool._normalise_transit_segments([{'railway':empty}])
    assert parts[0]['railway']=={}


@pytest.mark.parametrize('active',[{'trip':'G1'}, {'distance':'10000'}, {'unknown_field':'unrecognized activity'}])
def test_real_or_unrecognized_rail_is_not_erased_or_assumed_bus(active):
    raw=fixture(active)
    normalized=TravelPlanningTool._normalise_transit_segments(raw)
    assert normalized[0]['railway']==active
    assert assess_route_carbon('公交+地铁',8,'北京',transit_carbon_segments(raw))['carbon_kg'] is None


@pytest.mark.parametrize('bad',['broken', ['not an object'], True])
def test_malformed_nonempty_rail_rejected(bad):
    assert TravelPlanningTool._normalise_transit_segments([{'railway':bad}]) is None


def test_full_route_parser_no_fictitious_train_step(monkeypatch):
    tool=TravelPlanningTool();raw=fixture()
    monkeypatch.setattr(tool,'_gaode_geocode',lambda address,*a,**kw:{'location':'116.4,39.9' if address=='合成起点' else '116.41,39.91','city':'北京'})
    monkeypatch.setattr(tool,'_gaode_simple_route',lambda *a,**kw:None)
    def read(url,*a,**kw):
        return {'status':'1','route':{'transits':[{'distance':'8000','duration':'1200','cost':'3','segments':raw}]}} if '/transit/' in url else {'status':'0'}
    monkeypatch.setattr(tool,'_read_json',read)
    result=tool._gaode_route('合成起点','合成终点','synthetic-key')
    assert result and result['routes']
    route=result['routes'][0]
    assert route['type']=='公交+地铁' and route['includes_railway'] is False
    assert not any('班次与票务' in step for step in route['steps'])
    assert route['carbon_kg']==pytest.approx(.30198,abs=.00005)

