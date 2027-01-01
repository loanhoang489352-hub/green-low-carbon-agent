"""Replay synthetic public POIs. No external calls or stored conversations."""
from agent.travel import journey
from types import SimpleNamespace
import inspect,json
history={}
counts=[]
def record(i,n):
    return dict(id=f"test{i}", name=n, cityname="杭州市",adcode="330106",typecode="110000",location=f"120.1{i},30.2")
for day_no in (1,2):
    group=[record(i,n) for i,n in enumerate(["湖山博物馆","湖山博物馆","湖山博物馆(总馆)"])]
    options=[journey._point(p,p['name'],'杭州') for p in group]
    entry=dict(place_index=1,candidate_alternatives=options)
    day=dict(day=day_no,city="杭州",places=[],unresolved_places=[entry],requested_places=["湖山博物馆"])
    extra=[record(4,"东岸公园"),record(5,"东岸公园北门"),record(6,"古城墙")]
    if day_no==2:extra.extend([record(7,"植物园"),record(8,"艺术中心"),record(9,"滨江步道")])
    svc=SimpleNamespace(request=lambda *_:dict(status="1",pois=extra))
    fn=journey._offer_local_alternatives
    kw={"history":history} if "history" in inspect.signature(fn).parameters else {}
    fn([day],dict(day=day_no,place_index=1),{},"test",svc,**kw)
    counts.append([p['name'] for p in entry['candidate_alternatives']])
print(json.dumps(counts,ensure_ascii=False))