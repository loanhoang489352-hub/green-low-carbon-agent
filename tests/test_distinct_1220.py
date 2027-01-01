"""Synthetic map records only. Check the live pending slot through selection."""
from types import SimpleNamespace
import time
import pytest
from agent.travel import journey
from agent.travel.selection import selected_point, first_pending_stop
from tests.test_itinerary_journey_20261029 import journey_provider, model, TEXT


def poi(i, name, **kw):
    return dict(id=f"poi{i}", name=name, typecode="110000", location=f"120.15{i},30.25",
                adcode="330106", cityname="杭州市", **kw)


def slot(d=1):
    entry=dict(place_index=1, status="unmatched")
    return dict(day=d, city="杭州", requested_places=["湖山博物馆"], places=[], unresolved_places=[entry]), entry


def test_single_family_and_pool_excluding_confirmed():
    a,e = slot()
    family = [poi(1,"湖山博物馆"),poi(2,"湖山博物馆"),poi(3,"湖山博物馆(本馆)"),poi(4,"湖山博物馆西馆")]
    e["candidate_alternatives"] = [journey._point(p,p["name"],"杭州") for p in family]
    extra = [poi(5,"湖山博物馆-展区",parent="poi1"),poi(6,"另一个名字",parent="poi1"),poi(7,"东岸公园")]
    extra.append(dict(poi(8,"同址小景"),location=extra[-1]["location"]))
    b=SimpleNamespace(request=lambda *a:dict(status="1",pois=extra))
    journey._offer_local_alternatives([a],dict(day=1,place_index=1),{},"key",b,pool=[poi(9,"老街")])
    assert [p["id"] for p in e["candidate_alternatives"]]==["poi1","poi7","poi9"]


def test_multiple_days_real_selection_and_isolation(journey_provider,monkeypatch):
    original=journey._Budget.request
    def request(self,path,args):
        if "around" in path or "|" in args.get("keywords",""):
            return dict(status="1",pois=[poi(1,"河畔公园"),poi(2,"河畔公园东门"),poi(3,"湖山博物馆")])
        return original(self,path,args)
    monkeypatch.setattr(journey._Budget,"request",request)
    m=model(choice_first=True,origin="北京",confirmed_places={})
    j=None
    for i in range(4):
        j=journey.build_journey(m,TEXT,previous=j)
        pending=first_pending_stop(j)
        d,n=pending["day"],pending["place_index"]
        entry=j["days"][d-1]["places"][n-1]
        opts=entry["candidate_alternatives"]
        assert len(opts)==(3 if i==0 else 1)
        task=dict(task_id=m["task_id"],version=m["task_version"],status="active",itinerary=dict(journey=j))
        action=dict(type="travel_place",task_id=m["task_id"],task_version=m["task_version"],poi_id=opts[0]["id"],**pending)
        point=selected_point(task,action)
        m["confirmed_places"].setdefault(str(d),{})[str(n)]=point
        m["task_version"]+=1
        m["_selected_stop"]=True
    other=journey.build_journey(model(task_id="other",choice_first=True,origin="北京"),TEXT,previous=j)
    assert len(other["days"][0]["places"][0]["candidate_alternatives"])==3


def test_empty_is_not_selectable_and_manual_scope_preserved():
    day, e=slot()
    e.update(journey._point(poi(1,"湖山博物馆"),"湖山博物馆","杭州"))
    day.update(places=[e],unresolved_places=[],observed_at=time.time())
    pending=dict(day=1,place_index=1)
    history={"2.1":list(journey._site_keys(e,"杭州"))}
    journey._offer_local_alternatives([day],pending,{},"",None,history=history)
    assert e["candidate_alternatives"]==[]
    task=dict(task_id="a",version=1,status="active",itinerary=dict(journey=dict(task_id="a",task_version=1,days=[day])))
    with pytest.raises(ValueError):
        selected_point(task,dict(type="travel_place",task_id="a",task_version=1,poi_id=e["id"],**pending))
    journey._offer_local_alternatives([day],pending,dict(user_constraint_text="请去湖山博物馆"),"",None)
    assert e["candidate_scope"]=="address_check"
