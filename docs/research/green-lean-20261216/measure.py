"""Paired replay of synthetic energy tasks. Never load a production profile."""
import hashlib
import itertools
import json
import logging
from pathlib import Path
from types import SimpleNamespace


def measure(root, tmp, out):
    import paths
    import db_schema
    import llm
    from agent.core import GreenAgent
    from agent.energy.models import HouseholdProfile
    from agent.energy.personalization import remember_confirmed
    from user_profile.user_profile import UserProfileManager

    assert paths.DATA_DIR == tmp
    assert all(Path(p).resolve().is_relative_to(tmp) for p, _, _ in db_schema.SCHEMAS)
    db_schema.init_all_schemas()
    logging.disable(logging.WARNING)
    agent = GreenAgent.__new__(GreenAgent)
    agent.profile_manager = UserProfileManager()
    protocol = root / "docs/research/thesis-dynamic-20261213/energy/extra-protocol.md"
    choices = [line.strip("|").split("|") for line in protocol.read_text(encoding="utf8").splitlines()
               if line.startswith("|")][2:]
    goals = [x[0] for x in choices[:3]]
    request = "请根据已有资料给出家庭节能建议"
    device_sets = [["洗衣机", "空调"], ["洗衣机", "空调", "电热水器", "冰箱"]]
    calls = []

    def chat(messages, **kwargs):
        # Capture the actual model boundary before SDK serialization. No fixed
        # answer is scored for quality. A valid selection must survive the guard.
        calls.append(messages)
        return SimpleNamespace(model="offline-probe", error=None, content=json.dumps({
            "explanation": "按已有设备和家庭偏好选择可行动的建议。",
            "selected_action_ids": ["washer_full_load"], "confidence": 0.8,
            "follow_up_questions": []}, ensure_ascii=False))

    llm.get_llm_client = lambda **kw: SimpleNamespace(chat=chat)

    def seed(uid, people, bundle, old):
        fields = dict(city="beijing", family_size=people, appliances=device_sets[bundle],
                      monthly_electricity_bill=80, shower_minutes=8, shower_flow_lpm=9,
                      showers_per_person_week=5, water_price_per_m3=4, uses_gas=False, priority=old)
        profile = HouseholdProfile.from_dict(dict(user_id=uid, **fields))
        assert remember_confirmed(agent.profile_manager, uid, profile, fields)

    def run(uid, msg=request, session="next", model=False):
        answer = agent._handle_energy_planning(uid, msg, uid + session, None, llm_truly_available=model)
        info = answer.personalization_info
        assert info["plan_commit"]["status"] == "saved"
        if model:
            assert info["llm_reasoner"].get("selection_applied"), info["llm_reasoner"]
        plan = info["energy_plan"]
        ids = [act["id"] for act in plan["actions"]]
        assert [card["action_id"] for card in answer.recommendations] == ids[:3]
        assert all(act["source_ref"] for act in plan["actions"])
        return plan["profile_snapshot"]["priority"], ids, plan["actions"]

    def size(value):
        return {"chars": len(value), "bytes": len(value.encode("utf8"))}

    sizes, edits = [], []
    for people, bundle, goal in itertools.product([1, 3, 5], [0, 1], goals):
        uid = f"probe-house-{len(sizes):03}"
        seed(uid, people, bundle, goal)
        _, ids, actions = run(uid, model=True)
        assert len(calls) == len(sizes) + 1 and ids[0] == "washer_full_load"
        messages = calls[-1]
        content = "".join(m["content"] for m in messages)
        raw = messages[-1]["content"].split("[模板生成的方案]\n", 1)[1].split("\n\n[用户最近消息]", 1)[0]
        sent = json.loads(raw)["actions"]
        assert sorted(x["id"] for x in sent) == sorted(ids)
        original = {a["id"]: a for a in actions}
        for act in sent:
            saved = original[act["id"]]
            for key in ("title", "description", "difficulty", "source_ref", "fit_reason",
                        "missing_information", "estimate_kind", "estimate_period", *saved["quantified_fields"]):
                assert act[key] == saved[key]
        digest = hashlib.sha256(json.dumps(actions, sort_keys=True).encode()).hexdigest()
        sizes.append(dict(people=people, bundle=bundle, goal=goal, actions=len(ids),
                          complete_action_sha=digest, messages=size(content), plan=size(raw),
                          account_in_messages=uid in content))
    for target, *expressions in choices:
        control = target not in goals
        for old in (["easy"] if control else [goal for goal in goals if goal != target]):
            for idx, phrase in enumerate(expressions):
                uid = f"edit-house-{len(edits):03}"
                seed(uid, 3, 1, old)
                _, before, _ = run(uid, session="initial")
                now, after, _ = run(uid, phrase, "edit")
                later, ordered, _ = run(uid)
                stored = agent.profile_manager.get_profile(uid, refresh=True)["behavior_profile"]["home_energy_usage"]
                expected = old if control else target
                edits.append(dict(old=old, expected=expected, mode="control" if control else
                                  ("shortcut", "direct", "colloquial")[idx],
                                  matched=stored["priority"] == now == later == expected,
                                  stable=after == ordered, top3_changed=ordered[:3] != before[:3],
                                  ordered=ordered))
    from probe import CASES
    probes = []
    for target, phrases in CASES.items():
        old = "easy" if target != "easy" else "money"
        shortcut = next(e for e in edits if e["mode"] == "shortcut" and
                        e["expected"] == target and e["old"] == old)
        assert shortcut["matched"]
        for idx, phrase in enumerate(phrases):
            uid = f"probe-edit-{len(probes):03}"
            seed(uid, 3, 1, old)
            now, after, _ = run(uid, phrase, "edit")
            later, ordered, _ = run(uid)
            probes.append(dict(goal=target, index=idx, matched=now == later == target and
                               after == ordered == shortcut["ordered"]))
    result = {"calls": len(calls), "sizes": sizes, "edits": edits, "probes": probes}
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print("model calls", len(calls), "message chars", sum(r["messages"]["chars"] for r in sizes),
          "matched", sum(r["matched"] for r in edits), "of", len(edits))
