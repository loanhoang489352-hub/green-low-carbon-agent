from agent.travel import journey
from tests.test_itinerary_journey_20261029 import journey_provider, TEXT, model


def test_current_location_no_early_rooms_or_roads(journey_provider, monkeypatch):
    m=model(choice_first=True, origin='当前位置', origin_kind='current',
            accommodation_request='recommend', user_constraint_text=TEXT)
    rooms=[]
    def hotel(*args, **kwargs):
        rooms.append(kwargs.get('anchor'))
        return [{'id':'h','name':'合成住宿'}]
    monkeypatch.setattr(journey,'lookup_hotels',hotel)
    draft=journey.build_journey(m,TEXT)
    assert draft['choice_stage']=='stop' and not rooms and draft['coverage']['partial']
    assert all(not day['legs'] for day in draft['days'])
    assert len(journey_provider.requests)==4
    m['confirmed_places']={str(d['day']):{str(p['place_index']):dict(p,city='杭州')
                             for p in d['places']} for d in draft['days']}
    m['task_version']+=1
    lodging=journey.build_journey(m,TEXT,previous=draft)
    assert lodging['choice_stage']=='hotel' and rooms[0]['name']=='断桥'
    assert lodging['coverage']['legs_verified']==0
    m['task_version']+=1
    m['selected_hotel']=lodging['hotels'][0]
    final=journey.build_journey(m,TEXT,previous=lodging)
    assert 'choice_stage' not in final and len(rooms)==1
    assert final['coverage']['legs_verified']==2 and not final['coverage']['partial']


def test_auto_candidate_supplement_respects_explicit_names(journey_provider):
    import types
    extra=dict(journey_provider.places['雷峰塔'],typecode='110000')
    wrong=dict(journey_provider.places['苏州博物馆'],typecode='110000')
    entry={'place_index':1,'status':'unmatched'}
    days=[dict(day=1,city='杭州',places=[],unresolved_places=[entry],requested_places=['原景点'])]
    pos=dict(day=1,place_index=1)
    budget=types.SimpleNamespace(request=lambda *_:dict(status='1',pois=[wrong,extra]))
    journey._offer_local_alternatives(days,pos,dict(user_constraint_text='想去原景点'),'key',budget)
    assert not entry.get('candidate_alternatives')
    journey._offer_local_alternatives(days,pos,{},'key',budget)
    assert [p['name'] for p in entry['candidate_alternatives']]==['雷峰塔']


def test_replace_only_pending_slot_and_keep_confirmed(journey_provider):
    from agent.travel.itinerary import itinerary_turn, apply_itinerary_change
    m=model(choice_first=True, origin='当前位置', user_constraint_text=TEXT)
    j=m['journey']=journey.build_journey(m,TEXT)
    point=j['days'][0]['places'][0]
    point['selection_status']='user_confirmed'
    m['confirmed_places']={'1':{'1':point}}
    task={'user_id':'u','conversation_id':'c','version':1,'task_id':m['task_id'],'itinerary':m,'status':'active'}
    state={'active_domain':'travel','task_envelopes':{'travel':task}}
    def turn(n):
        return itinerary_turn(state,f'第1天第{n}站改为：雷峰塔',user_id='u',conversation_id='c')
    assert turn(1).act=='clarify'
    updated=apply_itinerary_change(task,turn(2).itinerary_change)['itinerary']
    assert updated['confirmed_places']==m['confirmed_places']
    assert updated['proposal']['days'][0]['stops'][1]['name']=='雷峰塔'
