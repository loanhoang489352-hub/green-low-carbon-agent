"""Offline scope experiment. Python standard library, deterministic, no user data."""
from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass
from itertools import product
from pathlib import Path


HERE = Path(__file__).resolve().parent
ENDS = (2, 5, 10, 20)
DAYS = (1, 3, 7, 14)
STRATEGIES = ("A", "B", "C", "D", "D_first", "D_check", "TTL")


@dataclass(frozen=True)
class Record:
    kind: str
    end: int | None = None


def worlds():
    """Truth = blocked-day set. Strategies receive records and day only."""
    long = Record("refusal")
    for visible in (True, False):
        for end in ENDS:
            yield ("dated" if visible else "undated", str(end), set(range(end)),
                   [Record("temporary", end if visible else None)])
    yield "long", "indefinite", set(DAYS), [long]
    yield "revision", "withdraw", set(), [long, Record("cleared")]
    yield "revision", "shorten", {0, 1}, [Record("temporary", 20), Record("temporary", 2)]
    yield "revision", "extend", set(DAYS), [Record("temporary", 2), Record("temporary", 20)]


def policy(strategy, records, day, half=5, penalty=30, reply=None):
    """Return eligibility, deduction in points out of 100, clarification count."""
    item = records[0] if strategy == "D_first" else records[-1]
    if strategy == "A" or item.kind == "cleared":
        return True, 0, 0
    if strategy == "B":
        return True, penalty, 0
    if strategy == "TTL":
        cutoff = (float("inf") if item.kind == "refusal" else item.end or half)
        return day >= cutoff, 0, 0
    if item.kind == "refusal":
        return False, 0, 0
    if strategy != "C" and item.end is not None:
        return day >= item.end, 0, 0
    if strategy == "D_check":
        return reply(), 0, 1
    return 2 ** (-day / half) <= 0.5, 0, 0


def evaluate(strategy, weight=7, half=5, penalty=30):
    # Integer arithmetic, weights in tenths. False = fallback top.
    target = 9 * weight + 3 * (10 - weight)
    other = 4 * weight + 8 * (10 - weight)
    for group, calendar, blocked, records in worlds():
        for day in DAYS:
            eligible = day not in blocked
            can, deduction, ask = policy(strategy, records, day, half, penalty,
                                         (lambda: eligible) if strategy == "D_check" else None)
            top = can and target - deduction > other
            yield {
                "strategy": strategy, "group": group, "calendar": calendar, "day": day,
                "input": "|".join(f"{r.kind}/{r.end}" for r in records),
                "target_score": target, "fallback_score": other, "deduction": deduction,
                "should_qualify": int(eligible), "qualifies": int(can), "top": int(top),
                "omitted": int(eligible and not can), "illegal_top": int(not eligible and top),
                "wrong_top": int(top != (eligible and target > other)), "ask": ask,
            }


def totals(rows):
    result = Counter()
    for r in rows:
        if r["group"] in ("dated", "undated"):
            result["temporary_omitted"] += r["omitted"]
            result["temporary_lost_top"] += r["should_qualify"] * (1 - r["top"])
            result["temporary_illegal_top"] += r["illegal_top"]
            result["err_" + r["group"]] += r["wrong_top"]
        elif r["group"] == "long":
            result["refusal_top"] += r["illegal_top"]
        else:
            result["revision_wrong_top"] += r["wrong_top"]
        result["wrong_top"] += r["wrong_top"]
        result["ask"] += r["ask"]
    return dict(result)


def perturb():
    results = []
    for true_end, observed, day in product(ENDS, ENDS, DAYS):
        if true_end == observed:
            continue
        expected = day in set(range(true_end, 29))
        observed_ok = policy("D", [Record("temporary", observed)], day)[0]
        c_ok = policy("C", [Record("temporary", observed)], day)[0]
        results.append({"actual": true_end, "recorded": observed, "day": day,
                        "D_error": int(expected != observed_ok), "C_error": int(expected != c_ok)})
    return results


def save_csv(name, rows):
    with (HERE / name).open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    runs = {s: list(evaluate(s)) for s in STRATEGIES}
    for rows in runs.values():
        assert len(rows) == 48
        assert sum(r["should_qualify"] for r in rows[:32]) == 12
        assert sum(r["should_qualify"] for r in rows[36:]) == 7
    assert all(a["qualifies"] == b["qualifies"] for a, b in zip(runs["D"], runs["TTL"]))
    noise = perturb()
    report = {
        "main": {s: totals(rows) for s, rows in runs.items()},
        "half": {h: totals(evaluate("C", half=h)) for h in (1, 2, 5, 10, 20)},
        "deduction": {p: totals(evaluate("B", penalty=p)) for p in (10, 20, 30)},
        "convenience": {s: totals(evaluate(s, weight=3)) for s in STRATEGIES},
        "wrong_end": {k: sum(r[k] for r in noise) for k in ("C_error", "D_error")},
    }
    save_csv("replay.csv", sum(runs.values(), []))
    save_csv("wrong_end.csv", noise)
    (HERE / "results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for scenario, rows in report.items():
        print(scenario)
        for method, row in rows.items():
            print(method, *row.values() if isinstance(row, dict) else [row])
