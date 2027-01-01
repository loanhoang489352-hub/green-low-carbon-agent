from copy import deepcopy
import time
import pytest
from agent.travel.selection import selected_point, first_pending_stop


def task():
    point = lambda i: {'id':str(i),'name':'合成公园','lng':118.1,'lat':32.1,'city':'南京','adcode':'320100','status':'verified','coordinate_system':'gcj02','source':'test','verified_at':'2026-12-06T00:00:00Z','provenance':'assistant_proposal','place_index':i}
    return {'status':'active','task_id':'t','version':1,'itinerary':{'journey':{'task_id':'t','task_version':1,'days':[{'day':1,'city':'南京','requested_places':['合成公园','合成公园'],'observed_at':time.time(),'places':[point(1),point(2)]}]}}}


def test_no_second_confirmation_before_first():
    t=task();a={'type':'travel_place','task_id':'t','task_version':1,'day':1,'place_index':2,'poi_id':'2'}
    with pytest.raises(ValueError, match='earlier'): selected_point(t,a)
    first=selected_point(t,{**a,'place_index':1,'poi_id':'1'})
    t['itinerary']['journey']['days'][0]['places'][0]=first
    assert selected_point(t,a)['selection_status']=='user_confirmed'


def test_legacy_later_confirmed_does_not_skip_first():
    t=task();day=t['itinerary']['journey']['days'][0]
    day['places'][1]['selection_status']='user_confirmed'
    assert first_pending_stop(t['itinerary']['journey'])=={'day':1,'place_index':1}
    day['places'][0]['provenance']='user_constraint'
    assert first_pending_stop(t['itinerary']['journey']) is None
