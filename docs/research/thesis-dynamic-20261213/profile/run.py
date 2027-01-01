"""Reproduce the finite, offline profile comparison with the repository functions."""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[3] / "src"
TOPICS = {
    "出行": ("公交地铁", "low_carbon_travel"),
    "家居": ("节能省电", "energy_saving"),
    "消费": ("网购包装", "green_consumption"),
    "饮食": ("饮食素食", "diet_eco"),
    "垃圾分类": ("垃圾回收", "waste_classification"),
}


def test_profile(home):
    sys.path.insert(0, str(SRC))
    os.environ.update(DATA_DIR=str(home), ENV_FILE=str(home / "no-env"),
                      KNOWLEDGE_BASE_DIR=str(home / "knowledge"), LOG_FILE=str(home / "app.log"),
                      LLM_MOCK="true", PYTHONDONTWRITEBYTECODE="1")
    sys.dont_write_bytecode = True
    os.chdir(home)

    def check(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            raise RuntimeError("Network not permitted")
        if event == "sqlite3.connect" and not Path(args[0]).resolve().is_relative_to(home):
            raise RuntimeError("Database outside experiment")

    sys.addaudithook(check)
    from user_profile import DynamicProfileUpdater, UserProfileManager, PersonalizedRecommendationEngine
    from agent.core import GreenAgent
    from db.connection import close_all
    from paths import DATA_DIR
    assert DATA_DIR == home
    agent = GreenAgent.__new__(GreenAgent)
    db = str(home / "user_profiles.db")
    manager = agent.profile_manager = UserProfileManager(db)
    updater = agent.dynamic_updater = DynamicProfileUpdater(db)

    def message(uid, topic):
        result = updater.analyze_message(uid, f"请解释{TOPICS[topic][0]}的含义", "knowledge_query")
        assert [i for i, s in result["detected_interests"]] == [TOPICS[topic][1]]
        agent._apply_dynamic_updates(uid, result)

    def probe(uid):
        profile = agent.get_user_profile(uid)
        learning = profile["preference_learning"]
        recs = PersonalizedRecommendationEngine().generate_recommendations(profile, count=3)
        return {
            "scores": {k: round(v, 8) for k, v in updater.get_learned_interests(uid)},
            "stage": profile["eco_profile"]["behavior_stage"],
            "inferred": learning["inferred_interests"], "confirmed": learning["confirmed_interests"],
            "rejected": learning["rejected_topics"],
            "confidence": {k: v["score"] for k, v in learning["learning_confidence"].items()},
            "actions": [r.action for r in recs], "categories": [r.category for r in recs],
            "difficulty": [r.difficulty for r in recs],
        }

    cases = []
    try:
        for i, (x, y) in enumerate(itertools.permutations(TOPICS, 2)):
            uid = f"synthetic-profile-{i}"
            manager.create_profile(uid)
            row = {"X": x, "Y": y, "blank": probe(uid)}
            message(uid, x)
            row["frozen"] = probe(uid)
            message(uid, y)
            row["one"] = probe(uid)
            message(uid, y)
            message(uid, y)
            row["three"] = probe(uid)
            assert manager.update_preference_learning(uid, interest=TOPICS[y][1], accepted=True)
            row["confirm"] = probe(uid)
            assert manager.update_preference_learning(uid, topic=TOPICS[y][1], accepted=False)
            row["reject"] = probe(uid)
            cases.append(row)
        stages = []
        uid = "synthetic-stage"
        manager.create_profile(uid)
        message(uid, "家居")
        for stage in ["无意向", "意向", "准备", "行动", "维持"]:
            assert manager.update_eco_profile(uid, {"behavior_stage": stage})
            stages.append(probe(uid))
    finally:
        close_all()

    metrics = {}
    for a, b in [("frozen", "blank"), ("one", "frozen"), ("three", "frozen"), ("three", "blank"),
                 ("three", "one"), ("confirm", "three"), ("reject", "confirm")]:
        metrics[f"{a}_vs_{b}"] = {
            "first_changed": sum(r[a]["actions"][:1] != r[b]["actions"][:1] for r in cases),
            "list_changed": sum(r[a]["actions"] != r[b]["actions"] for r in cases),
        }
    for key in ("blank", "frozen", "one", "three", "confirm", "reject"):
        metrics[f"{key}_Y_first"] = sum(r[key]["categories"][0] == r["Y"] for r in cases)
        metrics[f"{key}_Y_present"] = sum(r["Y"] in r[key]["categories"] for r in cases)
    metrics["Y_score_higher_after_three"] = sum(
        r["three"]["scores"][TOPICS[r["Y"]][1]] > r["three"]["scores"][TOPICS[r["X"]][1]]
        for r in cases)
    metrics["distinct_stage_lists"] = len({tuple(r["actions"]) for r in stages})
    metrics["distinct_stage_heads"] = len({r["actions"][0] for r in stages})
    lookup = {(r["X"], r["Y"]): r for r in cases}
    for key in ("one", "three"):
        metrics[f"reverse_changes_{key}"] = sum(
            lookup[x, y][key]["actions"] != lookup[y, x][key]["actions"]
            for x, y in itertools.combinations(TOPICS, 2))
    files = ["agent/core.py", "user_profile/user_profile.py", "user_profile/dynamic_updater.py",
             "user_profile/inferred_updates.py", "user_profile/learning_store.py",
             "user_profile/personalized_recommender.py", "user_profile/feedback_preferences.py"]
    return {
        "synthetic_only": True, "python": sys.version.split()[0],
        "source_sha256": {f: hashlib.sha256((SRC / f).read_bytes()).hexdigest() for f in files},
        "topics": TOPICS, "metrics": metrics, "cases": cases, "stages": stages,
    }


if __name__ == "__main__":
    old = Path.cwd()
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        try:
            result = test_profile(Path(tmp).resolve())
        finally:
            os.chdir(old)
    (HERE / "results.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(json.dumps(result["metrics"], ensure_ascii=False, indent=2))
    for s in result["stages"]:
        print(s["stage"], s["actions"], s["difficulty"])
