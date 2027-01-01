from tests.test_travel_intake import chat
from agent.travel.styles import options, nightly_limit, choice


def test_multiday_style_roundtrip(chat):
    agent, provider = chat
    provider.places['北京南站', '北京'] = provider.places['北京南站', None]
    for city in (None, '南京', '北京'):
        provider.places['南京', city] = ('118.79,32.06', '南京市', '025')
    opening = agent.chat_enhanced('synthetic-a', '我要去南京', user_city='北京', start_new=True)
    def turn(message):
        return agent.chat_enhanced('synthetic-a', message, opening.conversation_id, user_city='北京')
    turn('2天')
    turn('明天从北京南站出发')
    styles = turn('你帮我挑几个候选')
    assert styles.personalization_info['travel_intake_queue'] == ['trip_style']
    assert len(styles.personalization_info['trip_styles']) == 3
    assert not styles.tool_result
    result = turn('我选人文历史深度游，每晚预算380元')
    assert result.tool_result['request_kind'] == 'itinerary'
    journey = result.tool_result['itinerary']
    assert journey['nightly_limit'] == 380
    assert journey['style_name'] == '人文历史深度游'
    # A named departure now produces an independently verified city arrival.
    arrival = journey['arrival_plan']
    assert arrival['scope'] == 'one_way_city_arrival_only'
    assert arrival['status'] == 'verified' and arrival['routes']
    assert any('/direction/transit/' in url for url, _ in provider.requests)
    assert journey.get('choice_stage') and not journey.get('selected_hotel')


def test_preference():
    assert nightly_limit('总预算400元') is None
    assert nightly_limit('每晚预算260元') == 260
    assert choice('不想逛公园') is None
    assert options({'goal':'想了解当地历史'}, {'days':3}, {})[0]['code'] == 'culture'


def test_style_order_and_explicit_habit():
    from agent.travel.styles import annotate
    from agent.travel.journey import _straight_line_m
    items = [{'name':'市民公园','lat':31.1,'lng':120}, {'name':'博物馆','lat':31.01,'lng':120}]
    entry = dict(candidate_alternatives=items)
    for code, first in [('culture','博物馆'),('nature','市民公园'),('compact','博物馆')]:
        annotate(entry, dict(lat=31,lng=120), dict(trip_style=code), _straight_line_m)
        assert items[0]['name'] == first
    proof = {'status':'candidate','source':'chat_explicit'}
    profile = {'behavior_profile':{'travel_habits':{'commute_mode':'公交','_evidence':{'commute_mode':proof}}}}
    assert not options({}, {}, profile)[0]['reason']
    proof['status'] = 'confirmed'
    assert options({}, {}, profile)[0]['code']=='compact'


def test_compare_independent_confirmation_order_missing_and_short_walk():
    from agent.travel.strategies import compare
    def route(t, km, minutes, carbon, n=0):
        return dict(type=t, distance_km=km, duration_min=minutes, carbon_kg=carbon,
                    carbon_unit='kgCO2/人次', transfer_count=n)
    leg = dict(origin='a',destination='b',status='verified',
               routes=[route('步行',.3,4,0),route('骑行',.3,1,0)])
    other = dict(origin='b',destination='c',status='verified',
                 routes=[route('公交',4,14,.32,0),route('地铁',4,8,.4,1)])
    day = dict(day=1,places=[dict(id=k,name=k,place_index=i) for i,k in enumerate('abc',1)],legs=[leg,other])
    journey = dict(days=[day])
    combos = compare(journey,dict(trip_style='compact'))
    assert len(combos)==2 and '少换乘' in combos[0]['title']
    assert '18 分钟' in combos[0]['description'] and '12 分钟' in combos[1]['description']
    assert '骑行' not in str(combos)
    other['routes'][0]['carbon_kg']=None
    assert '碳排缺项' in compare(journey,dict(trip_style='compact'))[0]['description']
    other['status']='unavailable'
    assert '覆盖 1/2' in compare(journey,{})[0]['description']


def test_confirmed_hotel_connections_and_rail_never_counted_twice(monkeypatch):
    from agent.travel import journey, strategies
    from types import SimpleNamespace
    def point(name):
        return dict(name=name,id=name,city='杭州市',adcode='330106',lat=30.25,lng=120.16,status='verified')
    hotel = point('合成酒店')
    arrival = dict(status='verified', routes=[dict(type='铁路',distance_km=880,duration_min=350,
        journey_legs=[dict(mode='rail',arrival_stop='车站',destination_coord='120.18,30.25')])])
    data = dict(arrival_plan=arrival,days=[dict(day=i,places=[point(str(i))],legs=[]) for i in (1,2)])
    fake = dict(type='步行',duration_min=10,distance_km=.6,carbon_kg=0)
    monkeypatch.setattr(journey,'_route',lambda *a,**kw:dict(status='verified',routes=[fake]))
    model = dict(selected_hotel=hotel)
    budget = SimpleNamespace(calls=2,reason=None)
    rows = data['transfers'] = strategies.transfers(data,model,budget)
    assert len(rows)==3 and all(r.get('status')=='verified' for r in rows)
    assert '350 分钟' in strategies.compare(data,model)[0]['description']
    arrival['routes'][0]['journey_legs'][0]['destination_coord']='0,0'
    assert strategies.station(data,hotel) is None
    budget.reason='deadline'
    assert not any(r.get('status')=='verified' for r in strategies.transfers(data,model,budget))


def test_different_queries_for_unconstrained_candidates_preserve_named_pois():
    from agent.travel.journey import _offer_local_alternatives
    from agent.travel.styles import prompt
    from types import SimpleNamespace
    queries=[]
    def request(path, params):
        assert path == '/v3/place/text'
        queries.append(params['keywords'])
        return {'status':'1','pois':[]}
    entry=dict(place_index=1,status='unmatched')
    days=[dict(day=1,city='杭州',requested_places=['合成公共景点'],places=[],unresolved_places=[entry])]
    pos=dict(day=1,place_index=1)
    for style in ('nature','culture','compact'):
        model={'trip_style':style}
        _offer_local_alternatives(days,pos,model,'synthetic',SimpleNamespace(request=request))
        assert '用户点名' in prompt(model)
        model.update(user_constraint_text='想去合成公共景点')
        _offer_local_alternatives(days,pos,model,'synthetic',SimpleNamespace(request=request))
    assert len(queries)==3 and len(set(queries))==3
    assert '湿地' in queries[0] and '古城' in queries[1]


def test_skip_style_does_not_lose_prior_criteria(chat):
    agent, provider = chat
    start=agent.chat_enhanced("synthetic-a","后天从北京南站出发去长沙玩两天，住新街口附近",user_city="北京",start_new=True)
    assert start.personalization_info['travel_intake_queue']==['trip_style']
    result=agent.chat_enhanced("synthetic-a","跳过",start.conversation_id,user_city="北京")
    assert result.tool_result['request_kind']=='itinerary'
    saved=agent._dialogue_store.load('synthetic-a',start.conversation_id)
    assert not saved.get('travel_intake')
    assert saved['task_envelopes']['travel']['request_state']['origin']=='北京南站'

