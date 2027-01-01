"""Offline exercise. Run with --quiz, --check, or a case number."""
import argparse
import json
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from agent.loop import CentralLoop, ModelDecider, RuleDecider
from agent.run_context import RunContext, activate_run
from agent.tool_runtime import RunBudget
from agent.trace import Trace
from agent.travel.strategies import compare
from agent.turn_runtime import domain_tool, runtime


def route(line, minutes, fare, transfers):
    return dict(type="公共交通（含铁路）", line=line, duration_min=minutes,
                distance_km=180, transfer_count=transfers, cost_yuan=fare,
                journey_legs=[dict(mode="rail")])


def replay(reply="alternative", limit=7, variant="base"):
    routes = [route("A", 100, 150, 1), route("B", 130, 70, 2), route("C", 110, 120, 2)]
    if variant == "expensive":
        routes[1]["cost_yuan"], routes[2]["cost_yuan"] = 180, 160
    if variant == "direct":
        routes[1]["transfer_count"] = 0
    journey = dict(days=[], arrival_plan=dict(status="verified", routes=routes))
    requests = []

    def chat(messages, **kwargs):
        requests.append(json.loads(messages[-1]["content"]))
        return SimpleNamespace(content=reply, error=None)

    decider = RuleDecider() if reply is None else ModelDecider(lambda: SimpleNamespace(chat=chat))
    ctx = RunContext("offline-lesson", budget=RunBudget(max_model_calls=limit))
    trace = Trace()
    with activate_run(ctx):
        scheduler = runtime(trace)
        CentralLoop(goal={"domain": "travel"}, decider=decider).attach(scheduler)
        items = domain_tool("domain.execute", domain_tool, "travel.compare",
                            compare, journey, {}, trace=trace)
    actions = [event["action"] for event in scheduler.events]
    lines = [item["steps"][0].split(" · ")[-1] for item in items]
    checks = trace.to_dict()[-1]["detail"]["public_args"]["checks"]
    return actions, requests, ctx.budget.model_calls, lines, checks


# Predictions are checked separately from the project implementation.
CASES = [
    ("只用规则", dict(reply=None), (0, 0, "AB")),
    ("模拟回复 alternative", {}, (1, 1, "AC")),
    ("模拟回复 write", dict(reply="write"), (1, 1, "AB")),
    ("模型调用上限为 1，模拟回复 alternative", dict(limit=1), (1, 0, "AB")),
    ("B、C 票价改为 180、160，模拟回复 alternative", dict(variant="expensive"), (0, 0, "AC")),
    ("B 的换乘数改为 0，模拟回复 alternative", dict(variant="direct"), (0, 0, "AB")),
    ("模拟回复 fare", dict(reply="fare"), (1, 1, "AB")),
    ("模型调用上限为 2，模拟回复 alternative", dict(limit=2), (1, 1, "AC")),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=int, nargs="?", choices=range(1, len(CASES)+1))
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--quiz", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()
    print("合成线路（分钟、元、换乘次数） A 100/150/1   B 130/70/2   C 110/120/2")
    print("各题独立。默认上限 7、已用 0、reserve 2，缺少可比碳排和步行数据。")
    score = total = 0
    for i, (title, settings, expected) in enumerate(CASES, 1):
        if args.case and args.case != i:
            continue
        print(f"\n{i}. {title}")
        guess = None
        if args.quiz:
            guess = input("预测重规划动作次数、模拟请求次数、入选顺序（如 0 0 AB）> ").upper().split()
        actions, requests, charged, lines, checks = replay(**settings)
        actual = (actions.count("compare.replan"), len(requests), "".join(lines))
        if actual != expected or charged != len(requests):
            raise AssertionError((title, actual, expected, charged, actions, checks))
        total += 1
        if args.quiz:
            correct = guess == list(map(str, actual))
            score += correct
            print("预测正确" if correct else "对照执行顺序再看一次")
        print("结果", *actual)
        if not args.check:
            print(" → ".join(actions))
            print("模拟请求载荷", requests, "预算计数", charged)
            for check in checks:
                print(" ", check["action"], check["origin"], check["result"])
    if args.quiz:
        print(f"命中 {score}/{total}。请解释同一结果为何可能有多条执行路径。")
    print(f"{total} 组程序断言通过")


if __name__ == "__main__":
    main()
