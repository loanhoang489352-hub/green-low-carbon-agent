"""Recompute a sanitized summary; no account records or model text in the output."""
from hashlib import sha256
import json
from pathlib import Path
import sys


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def paired(old, new):
    assert len(old["sizes"]) == len(new["sizes"]) == old["calls"] == new["calls"] == 18
    assert len(old["edits"]) == len(new["edits"]) == 21
    for a, b in zip(old["sizes"], new["sizes"]):
        for field in ("people", "bundle", "goal", "complete_action_sha"):
            assert a[field] == b[field], field
        assert not b["account_in_messages"]
    output = {"calls_per_version": old["calls"], "identical_ordered_action_hashes": len(old["sizes"])}
    for field in ("messages", "plan"):
        output[field] = {}
        for unit in ("chars", "bytes"):
            before, after = [[s[field][unit] for s in arm["sizes"]] for arm in (old, new)]
            output[field][unit] = dict(before=sum(before), after=sum(after),
                reduction_percent=round(100 * (1 - sum(after) / sum(before)), 3),
                halved_cases=sum(2 * b <= a for a, b in zip(before, after)))
    output["edits"] = {}
    output["additional_cases"] = {}
    for key, arm in (("before", old), ("after", new)):
        assert len(arm["probes"]) == 12
        output["additional_cases"][key] = [row["matched"] for row in arm["probes"]]
    for mode in ("shortcut", "direct", "colloquial", "control"):
        def score(arm):
            rows = [e for e in arm["edits"] if e["mode"] == mode]
            return dict(cases=len(rows), matched=sum(e["matched"] and e["stable"] for e in rows),
                        top3_changed=sum(e["top3_changed"] for e in rows))
        output["edits"][mode] = dict(before=score(old), after=score(new))
    assert all(e["matched"] and e["stable"] for e in new["edits"])
    for row in new["edits"]:
        if row["mode"] != "control":
            shortcut = next(e for e in old["edits"] if e["mode"] == "shortcut" and
                            (e["expected"], e["old"]) == (row["expected"], row["old"]))
            assert row["ordered"] == shortcut["ordered"]
    return output


def route_sizes(long_geometry):
    from tests.test_tool_observation_20261216 import sample_routes
    from agent.travel.observation import route_observation

    output = sample_routes(long_geometry)
    original = json.dumps(output, ensure_ascii=False, default=str)
    compact = route_observation(output)
    def stats(text):
        try:
            count = len(json.loads(text)["routes"])
        except json.JSONDecodeError:
            count = None
        return {"chars": len(text), "bytes": len(text.encode()), "parsed_routes": count}
    return {"raw": stats(original), "before_decision": stats(original[:4000]),
            "before_review": stats(original[:500]), "after_each": stats(compact)}


def main(name):
    base = Path(__file__).resolve().parents[3] / ".dev-run/green-lean-20261216"
    test = base / (name + "-test")
    record = read(base / (name + "-build.json"))
    manifest = base / name / "manifest.json"
    assert sha256(manifest.read_bytes()).hexdigest() == record["manifest_sha256"]
    for key, expected in read(manifest)["files"].items():
        for folder in (base / name, test):
            assert sha256((folder / key).read_bytes()).hexdigest() == expected
    sys.path[:0] = [str(test / "src"), str(test)]
    data = {"build": record, "energy": paired(read(base / "reference.json"), read(base / (name + "-test.json"))),
            "routes": {"short": route_sizes(False), "long": route_sizes(True)}}
    (base / (name + "-check.json")).write_text(json.dumps(data, indent=2), encoding="utf8")
    print(data["energy"], data["routes"])


if __name__ == "__main__":
    main(sys.argv[1])
