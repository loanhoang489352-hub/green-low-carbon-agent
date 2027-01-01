"""Offline diagnostic, run from the project root. Prints observations, not an acceptance score."""
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch
import hashlib
import logging
import os
import re
import shutil
import sys

root = Path.cwd()
release = root / ".public-run/releases/20261231-022242-79ce66"
manifest = hashlib.sha256((release / "manifest.json").read_bytes()).hexdigest()
if manifest != "5d3ab620e398712ed7f8c1c446b9c0a1a00f3bbdbb8f09852fd27334cb246a95":
    raise SystemExit("Unexpected release manifest")
sandbox = Path(mkdtemp(prefix="diag0101-", dir=root / ".dev-run"))
for key in list(os.environ):
    if re.search("NEO4J|VAULT|OBSIDIAN|API_KEY|JEV|TOKEN|PASSWORD|_SECRET|^MCP_|^PYTHONPATH", key):
        os.environ.pop(key, None)
os.environ.update(DATA_DIR=str(sandbox / "data"), ENV_FILE=str(sandbox / "no-env"),
                  KNOWLEDGE_BASE_DIR=str(sandbox / "kb"), LLM_MOCK="1")
os.chdir(sandbox)
sys.path.insert(0, str(release / "src"))
logging.disable(logging.CRITICAL)


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise OSError("Offline diagnosis")


sys.addaudithook(offline)
import agent
assert Path(agent.__file__).resolve().is_relative_to(release)
if "--suite" in sys.argv:
    import pytest
    (sandbox / "tests").mkdir()
    (sandbox / "tests/__init__.py").touch()
    for test in ("conftest", "test_choice_first", "test_itinerary_unmatched_place_correction_20261208",
                 "test_itinerary_journey_20261029", "test_profile_domains", "test_task_context_20261022"):
        shutil.copyfile(root / f"tests/{test}.py", sandbox / f"tests/{test}.py")
    for rel in ("plugins/profile_skills.py", "src/agent/graph/nodes.py"):
        (sandbox / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(release / rel, sandbox / rel)
    sys.path.insert(0, str(sandbox))
    sys.exit(pytest.main(["tests", "--basetemp=" + str(sandbox / "tmp"), "-q",
                          "-p", "no:cacheprovider", "--tb=short", "--disable-warnings"]))

from agent.travel.itinerary import itinerary_turn, apply_itinerary_change, pending_stop_prompt
from agent.travel.selection import first_pending_stop
from agent.travel.journey import _resolve, _offer_local_alternatives
from agent.routing.task_context import task_prompt_message
from agent.skills.profile_mining_skill import ProfileMiningSkill, parse_message
from agent.skills.skill import SkillContext
from user_profile.user_profile import UserProfileManager
from user_profile.conversation_facts import apply_explicit_profile_updates


class MapFixture:
    reason = None

    def request(self, *args):
        return {"status": "1", "pois": [self.poi] if self.poi else []}


provider = MapFixture()
name = "合成星光城"
for n, kind in [(name, "风景名胜"), (name, "购物服务"), (name + "步行街", "风景名胜"),
                (name + "景区", "风景名胜"), (name + "-停车场", "交通设施"), ("", "")]:
    provider.poi = dict(id="synthetic", cityname="杭州市", adcode="330106", name=n,
                        location="0,0", type=kind) if n else {}
    print("map", n, kind, _resolve(name, "杭州", "", provider)[1])

places = [dict(name=n, selection_status="user_confirmed", place_index=i, status="verified",
               provenance="user_confirmation", city="杭州", id=f"p{i}")
          for i, n in enumerate(["合成公园", "合成博物馆"], 1)]
day = dict(day=1, city="杭州", requested_places=[p["name"] for p in places] + ["合成广场"],
           places=places, unresolved_places=[dict(name="合成广场", status="unmatched",
                                                  place_index=3, candidate_alternatives=[])])
journey = dict(task_id="task1", task_version=1, choice_stage="stop", days=[day],
               coverage={"places_verified": 2, "partial": True})
model = dict(schema_version=1, task_id="task1", task_version=1, duration_days=1, base_city="杭州",
             day_stops={}, day_suggestions={}, journey=journey,
             confirmed_places={"1": {str(i): p for i, p in enumerate(places, 1)}})
task = dict(user_id="a", conversation_id="c", version=1, task_id="task1", itinerary=model,
            status="active", domain="travel", goal="合成测试行程")
state = {"active_domain": "travel", "task_envelopes": {"travel": task}}


def turn(message):
    return itinerary_turn(state, message, user_id="a", conversation_id="c")


edit = "第1天第3站改为：" + name
first = turn(edit)
changed = apply_itinerary_change(task, first.itinerary_change)["itinerary"]
print("first", first.rule, changed["proposal"]["days"][0]["stops"][-1]["name"] == name,
      changed["confirmed_places"] == model["confirmed_places"])
# Simulate the next turn after the new name was saved and no POI survived validation.
prompt = pending_stop_prompt(journey, first_pending_stop(journey))
day["requested_places"][2] = day["unresolved_places"][0]["name"] = name
model["user_constraint_text"] = name
_offer_local_alternatives([day], first_pending_stop(journey), model, "", provider)
print("same prompt", prompt == pending_stop_prompt(journey, first_pending_stop(journey)))
quoted = "现在把第1天第3站改为“" + name + "”"
for text in [edit, "星光城", quoted, "记录这个问题，无法正确组装上下文。", "记录本次对话，上下文异常"]:
    demand = turn(text)
    print("edit route", text, demand and (demand.rule, (demand.itinerary_change or {}).get("op")))
edited = apply_itinerary_change(task, turn(quoted).itinerary_change)["itinerary"]
print("quoted edit confirmations", len(edited.get("confirmed_places", {}).get("1") or {}))
for updates in [[], [edit], [edit] + ["继续确认偏好" * 50 + str(i) for i in range(25)]]:
    task["updates"] = updates
    msg = task_prompt_message(state, "travel", user_id="a", conversation_id="c")
    print("prompt", len(updates), {k: k in str(msg) for k in ["pending_stop", name, "合成博物馆", "unmatched"]})

manager = UserProfileManager(sandbox / "profiles.db")
samples = ["我要去杭州一日游", "北京南站", "我住南京", "选3个景点", "我家没空调", "这次不考虑省钱",
           "我家四口，如果有空调会怎样", "以后优先推荐地铁，能少换乘就少换乘",
           "我平时宁愿多坐一会地铁，也不喜欢换乘，不过今天赶时间，打车吧。", "我每天坐地铁上班",
           "我家有四口人", "我家没有空调", "我家有空调", "我朋友喜欢地铁", "我家四口", "我家没装空调",
           "我今天坐地铁上班", "我家房屋面积是120平方米", "我今天不想坐地铁", "我住在南京市"]
for index, message in enumerate(samples, 1):
    uid = f"synthetic-{index}"
    manager.create_profile(uid)
    candidates = [(f.field, f.value, f.confidence) for f in parse_message(message)]
    result = apply_explicit_profile_updates(manager, uid, message)
    print(index, candidates, result["updated_fields"], result["saved"])
for index, (before, after) in enumerate([
    ("我家有空调", "我家现在没有空调了"), ("我家有空调", "我家没空调"),
    ("我家有三口人", "我家四口"), ("我住在上海市", "我住南京"),
    ("我每天坐地铁上班", "我现在不坐地铁上班了"), ("我每天坐地铁上班", "我今天打车上班"),
    ("我每天坐地铁上班", "我现在每天开车上班"), ("我家有三口人", "我家有四口人，如果有空调会怎样"),
    ("我家有三口人", "我家有四口人")], 1):
    uid = f"pair-{index}"
    manager.create_profile(uid)
    original = apply_explicit_profile_updates(manager, uid, before)
    result = apply_explicit_profile_updates(manager, uid, after)
    profile = manager.get_profile(uid, refresh=True)["behavior_profile"]
    fields = {**profile["home_energy_usage"], **profile.get("travel_habits", {})}
    print("pair", index, result["updated_fields"],
          {field.split(".")[-1]: fields.get(field.split(".")[-1]) for field in original["updated_fields"]})
with patch.object(ProfileMiningSkill, "_mine", side_effect=ValueError("synthetic")), \
        patch("user_profile.conversation_facts.apply_explicit_profile_updates") as writer:
    r = ProfileMiningSkill().execute(SkillContext(user_id="synthetic-1", message="我家有四口人",
                                                metadata={"profile_manager": manager}))
    print("standalone failure", r.success, writer.call_count)
