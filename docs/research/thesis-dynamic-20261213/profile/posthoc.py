"""Exploratory analysis of a tie-break, without editing the product or original results."""
import json
import os
import sys
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from run import HERE, SRC, TOPICS


def experiment(home):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SRC))
    os.environ.update(DATA_DIR=str(home), ENV_FILE=str(home / "no-env"),
                      KNOWLEDGE_BASE_DIR=str(home / "knowledge"), LOG_FILE=str(home / "app.log"),
                      LLM_MOCK="true")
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
    original = json.loads((HERE / "results.json").read_text(encoding="utf8"))
    previous = {(r["X"], r["Y"]): r for r in original["cases"]}

    def compare(uid):
        profile = agent.get_user_profile(uid)
        inferred = profile["preference_learning"]["inferred_interests"]
        strength = dict(updater.get_learned_interests(uid))
        out = {}
        for method in ("original", "tie"):
            engine = PersonalizedRecommendationEngine()
            lib = engine.ACTION_LIBRARY
            if method == "tie":
                # Reorder only the occupied slots of inferred categories. The repository
                # still sorts by feedback and confirmation and filters explicit rejections.
                names = [cat for cat in lib if TOPICS[cat][1] in inferred]
                ranked = iter(sorted(names, key=lambda c: -strength[TOPICS[c][1]]))
                sequence = [next(ranked) if cat in names else cat for cat in lib]
                engine.ACTION_LIBRARY = {cat: lib[cat] for cat in sequence}
            recs = engine.generate_recommendations(profile, count=3)
            out[method] = {"categories": [r.category for r in recs],
                           "actions": [r.action for r in recs]}
        return out

    cases, stats = [], {}
    try:
        for nx, ny in [(1, 3), (3, 1), (1, 1), (3, 3)]:
            rows = []
            for x, y in permutations(TOPICS, 2):
                uid = f"synthetic-posthoc-{len(cases)}"
                manager.create_profile(uid)
                for name in [x] * nx + [y] * ny:
                    res = updater.analyze_message(uid, f"请解释{TOPICS[name][0]}的含义", "knowledge_query")
                    assert [t for t, _ in res["detected_interests"]] == [TOPICS[name][1]]
                    agent._apply_dynamic_updates(uid, res)
                scores = dict(updater.get_learned_interests(uid))
                sx, sy = [scores[TOPICS[a][1]] for a in (x, y)]
                row = {"X": x, "Y": y, "nx": nx, "ny": ny, "sx": round(sx, 8), "sy": round(sy, 8),
                       "frequent": None if nx == ny else x if nx > ny else y,
                       "stronger": None if sx == sy else x if sx > sy else y,
                       "inferred": compare(uid)}
                if nx == 1:
                    prior = previous[x, y]["one" if ny == 1 else "three"]
                    assert row["inferred"]["original"]["actions"] == prior["actions"]
                assert manager.update_preference_learning(uid, interest=TOPICS[x][1], accepted=True)
                row["confirm_X"] = compare(uid)
                assert manager.update_preference_learning(uid, topic=TOPICS[x][1], accepted=False)
                row["reject_X"] = compare(uid)
                cases.append(row)
                rows.append(row)
            result = {}
            for method in ("original", "tie"):
                summary = {}
                for field in ["Y", "frequent", "stronger"]:
                    eligible = [r for r in rows if r[field] is not None]
                    summary[field] = [sum(r["inferred"][method]["categories"][0] == r[field] for r in eligible),
                                      len(eligible)]
                summary["confirmed_X_heads"] = sum(r["confirm_X"][method]["categories"][0] == r["X"] for r in rows)
                summary["rejected_X_present"] = sum(r["X"] in r["reject_X"][method]["categories"] for r in rows)
                result[method] = summary
            result["changed_head"] = sum(r["inferred"]["original"]["actions"][0] !=
                                         r["inferred"]["tie"]["actions"][0] for r in rows)
            stats[f"{nx}-{ny}"] = result
    finally:
        close_all()
    return {"exploratory": True, "stats": stats, "cases": cases}


if __name__ == "__main__":
    previous_dir = Path.cwd()
    with TemporaryDirectory(dir=HERE) as tmp:
        try:
            data = experiment(Path(tmp).resolve())
        finally:
            os.chdir(previous_dir)
    print(data["stats"])
    (HERE / "posthoc.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
