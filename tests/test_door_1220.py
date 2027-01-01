import time
from types import SimpleNamespace as NS
from agent.travel.request import parse_travel_request
from agent.travel.intake import is_trip_request
from agent.travel.handler import ItineraryHandler
from agent.travel.journey import _offer_local_alternatives


def test_transport_even_with_green_form_and_business():
    for text in ("从北京到上海怎么走？请规划低碳出行。", "从北京到上海出差3天，不安排景点", "从北京到上海开会", "我要去上海"):
        req = parse_travel_request(text)
        assert not is_trip_request(vars(req), text) and req.destination == "上海", req
    text = "从北京到上海旅游，请规划低碳行程。"
    assert is_trip_request(vars(parse_travel_request(text)), text)


def test_start_and_current_location():
    calls = []
    def execute(**args):
        calls.append(args)
        return NS(success=True,data=dict(origin=args["origin"],destination=args["destination"],
            routes=[dict(type="公交",distance_km=70,duration_min=98)]))
    svc = NS(intercity_tool_factory=lambda:NS(execute=execute),current_location=None)
    handler = ItineraryHandler(svc,None)
    w = NS(model={},request=parse_travel_request("从北京到上海旅游"),journey={"choice_stage":"stop"},
           invocation=NS(trace=None,user_id="test",conversation_id="demo"))
    handler._attach_city_arrival(w)
    assert w.journey["arrival_plan"]["status"]=="verified"
    w.model["journey"],w.journey = w.journey,{}
    handler._attach_city_arrival(w)
    assert len(calls)==1
    w.request=parse_travel_request("从当前位置到上海旅游")
    svc.current_location=dict(source="browser",lat=39.9,lng=116.4,coordinate_system="gcj02",accuracy_m=40,acquired_at=0)
    handler._attach_city_arrival(w)
    assert w.journey["arrival_plan"]["status"]=="location_required" and len(calls)==1
    svc.current_location["acquired_at"]=time.time()*1000
    handler._attach_city_arrival(w)
    assert calls[-1]["location"]["lng"]==116.4 and w.journey["arrival_plan"]["origin_kind"]=="current"


def test_eight_valid_choices():
    pois = [dict(cityname="上海市",adcode="310101",typecode="110000",name="合成公园"+str(i),id=str(i),location=f"121.5{i},31.2") for i in range(10)]
    pois[0].update(cityname="南京市",adcode="320102")
    slot=dict(place_index=1)
    day=dict(city="上海",day=1,requested_places=["公园"],places=[],unresolved_places=[slot])
    _offer_local_alternatives([day],dict(day=1,place_index=1),{},"test",NS(request=lambda *a: dict(status="1",pois=pois)))
    assert [p["id"] for p in slot["candidate_alternatives"]]==list("12345678")
