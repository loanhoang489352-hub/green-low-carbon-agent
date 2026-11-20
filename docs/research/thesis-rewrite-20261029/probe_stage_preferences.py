"""Reproducible synthetic probes; writes only beneath the isolated probe root.

No LLM, network, production database, or application server is invoked.  This
script observes existing application functions without changing them.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid


PROJECT = Path(__file__).resolve().parents[3]
PROBE_ROOT = (PROJECT / ".dev-run/thesis-rewrite-20261029/probe").resolve()
OUTPUT = Path(__file__).with_name("probe-stage-preferences.json")


def configure_isolation() -> None:
    for name in ("data", "temp"):
        (PROBE_ROOT / name).mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = str(PROBE_ROOT / "data")
    os.environ["TEMP"] = os.environ["TMP"] = str(PROBE_ROOT / "temp")
    os.environ["TMPDIR"] = str(PROBE_ROOT / "temp")
    os.environ["LLM_MOCK"] = "true"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True
    tempfile.tempdir = str(PROBE_ROOT / "temp")
    sys.path.insert(0, str(PROJECT / "src"))


def learning_rows(db_path: Path, user_id: str) -> list[dict]:
    with sqlite3.connect(str(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(
            "SELECT interest_id,score,observations,updated_at "
            "FROM profile_interest_learning WHERE user_id=? ORDER BY interest_id",
            (user_id,),
        )]


def source_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def self_calls(node: ast.AST) -> list[dict]:
    result = []
    for child in ast.walk(node):
        if (isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and isinstance(child.func.value, ast.Name)
                and child.func.value.id == "self"):
            result.append({"method": child.func.attr, "line": child.lineno})
    return sorted(result, key=lambda item: item["line"])


def ast_routing() -> dict:
    source_path = PROJECT / "src/agent/core.py"
    source = source_path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    agent_class = next(node for node in tree.body
                       if isinstance(node, ast.ClassDef) and node.name == "GreenAgent")
    methods = {node.name: node for node in agent_class.body
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    focus = []
    for method in methods.values():
        for node in ast.walk(method):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "strategy"
                    and node.func.attr == "get"
                    and node.args and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value == "focus"):
                focus.append({"method": method.name, "line": node.lineno,
                              "method_start": method.lineno,
                              "method_end": method.end_lineno,
                              "source": ast.get_source_segment(source, node)})
    wrapper = methods["chat_enhanced"]
    implementation = methods["_chat_enhanced_impl"]
    direct = self_calls(wrapper)
    prior_returns = []
    first_focus_line = min(row["line"] for row in focus
                           if row["method"] == implementation.name)
    for node in ast.walk(implementation):
        if isinstance(node, ast.Return) and node.lineno < first_focus_line:
            prior_returns.append({"line": node.lineno,
                                  "expression": ast.unparse(node.value)[:260] if node.value else None})
    early_branches = []
    for node in ast.walk(implementation):
        if isinstance(node, ast.If) and node.lineno < first_focus_line:
            returns = [n for body_item in node.body for n in ast.walk(body_item)
                       if isinstance(n, ast.Return) and n.lineno < first_focus_line]
            if returns:
                early_branches.append({"line": node.lineno,
                                       "condition": ast.unparse(node.test),
                                       "return_lines": sorted(n.lineno for n in returns)})
    return {
        "file": str(source_path), "sha256": source_hash(source_path),
        "focus_merge_locations": sorted(focus, key=lambda row: row["line"]),
        "chat_enhanced_direct_self_calls": direct,
        "wrapper_calls_impl": any(row["method"] == "_chat_enhanced_impl" for row in direct),
        "wrapper_literal_focus_present": '"focus"' in ast.get_source_segment(source, wrapper),
        "returns_before_focus_merge": sorted(prior_returns, key=lambda row: row["line"]),
        "branch_conditions_before_focus_merge": sorted(early_branches, key=lambda row: row["line"]),
        "interpretation": "AST establishes the wrapper-to-implementation call and the location of the merge; early-return routes can bypass this merge. It does not establish runtime branch coverage or model behavior.",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--read-interest", nargs=2, metavar=("DB", "USER"))
    args = parser.parse_args()
    configure_isolation()
    if args.read_interest:
        db_path = Path(args.read_interest[0]).resolve()
        if not db_path.is_relative_to(PROBE_ROOT):
            raise ValueError("Child read must stay under probe root")
        from user_profile.learning_store import ProfileLearningStore
        store = ProfileLearningStore(db_path)
        print(json.dumps({"pid": os.getpid(), "scores": store.scores(args.read_interest[1]),
                          "rows": learning_rows(db_path, args.read_interest[1])}, ensure_ascii=False))
        return

    started = time.perf_counter()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:8]
    profile_db = PROBE_ROOT / "data" / ("stage_" + run_id + ".db")
    learning_db = PROBE_ROOT / "data" / ("learning_" + run_id + ".db")
    from user_profile.user_profile import UserProfileManager
    from user_profile.dynamic_updater import DynamicProfileUpdater
    from llm import build_system_prompt
    from llm.response_generator import HybridResponseGenerator

    manager = UserProfileManager(str(profile_db))
    # A truthy inert dependency bypasses client construction; only the actual
    # deterministic suggestion method is called, with no generated replacement.
    hybrid = HybridResponseGenerator(rule_based_generator=None, llm_generator=object())
    stages = []
    for index, stage in enumerate(("无意向", "意向", "准备", "行动", "维持")):
        user_id = "synthetic_thesis_stage_" + str(index)
        manager.create_profile(user_id)
        manager.update_eco_profile(user_id, {"behavior_stage": stage})
        strategy = manager.get_suggestion_strategy(user_id)
        context = {"knowledge_level_chinese": "了解", "behavior_stage": stage,
                   "primary_interests": ["energy_saving"], "communication_style": "通俗",
                   **strategy}
        prompt = build_system_prompt(context)
        suggestions = hybrid._get_suggestions(context)
        stages.append({"stage": stage, "strategy": strategy,
                       "prompt_chars": len(prompt),
                       "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                       "prompt": prompt, "suggestions": suggestions,
                       "suggestion_count": len(suggestions)})
    groups = {}
    for row in stages:
        identity = json.dumps(row["suggestions"], ensure_ascii=False)
        groups.setdefault(identity, []).append(row["stage"])

    learner = DynamicProfileUpdater(db_path=learning_db)
    user_a, user_b = "synthetic_thesis_interest_a", "synthetic_thesis_interest_b"
    sequence = []
    for index in range(3):
        analysis = learner.analyze_message(user_a, "节能节电省电", "knowledge_query")
        sequence.append({"step": index + 1,
                         "detected_interests": analysis["detected_interests"],
                         "rows": learning_rows(learning_db, user_a)})
    child = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--read-interest", str(learning_db), user_a],
        check=True, capture_output=True, text=True, encoding="utf-8", env=os.environ.copy(),
        timeout=30,
    )
    restarted = json.loads(child.stdout.strip())
    before_b = learning_rows(learning_db, user_b)
    learner.analyze_message(user_b, "节能节电省电", "knowledge_query")
    after_b, a_after_b = learning_rows(learning_db, user_b), learning_rows(learning_db, user_a)
    paths_to_hash = (
        "src/user_profile/user_profile.py", "src/user_profile/dynamic_updater.py",
        "src/user_profile/learning_store.py", "src/llm/__init__.py",
        "src/llm/response_generator.py", "src/agent/core.py",
    )
    result = {
        "run_id": run_id, "recorded_at": datetime.now(timezone.utc).isoformat(),
        "synthetic_only": True, "llm_or_network_calls": 0,
        "python": sys.version, "executable": sys.executable, "platform": platform.platform(),
        "parent_pid": os.getpid(), "isolation_root": str(PROBE_ROOT),
        "DATA_DIR": os.environ["DATA_DIR"], "TEMP": os.environ["TEMP"],
        "profile_db": str(profile_db), "learning_db": str(learning_db),
        "source_hashes": {path: source_hash(PROJECT / path) for path in paths_to_hash},
        "stage_probe": stages, "unique_prompt_count": len({row["prompt_sha256"] for row in stages}),
        "unique_suggestion_list_count": len(groups),
        "suggestion_list_stage_groups": list(groups.values()),
        "interest_probe": {"synthetic_message": "节能节电省电", "sequence": sequence,
                           "new_process_read": restarted,
                           "other_account_before": before_b,
                           "other_account_after_one_message": after_b,
                           "first_account_after_other_account_update": a_after_b},
        "core_ast_probe": ast_routing(),
        "limits": ["Component probes are not end-to-end live-model trials.",
                   "Prompt differences do not prove behavior change or user benefit.",
                   "Three repeated messages are correlated synthetic events, not independent participants.",
                   "The process restart probe reads an existing isolated database; it does not simulate crash durability."],
    }
    result["elapsed_seconds"] = time.perf_counter() - started
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(OUTPUT), "stage_prompt_chars": [row["prompt_chars"] for row in stages],
                      "unique_prompt_count": result["unique_prompt_count"],
                      "unique_suggestion_list_count": len(groups),
                      "score_sequence": [row["rows"][0]["score"] for row in sequence],
                      "observations": [row["rows"][0]["observations"] for row in sequence],
                      "restarted_pid": restarted["pid"],
                      "focus_locations": result["core_ast_probe"]["focus_merge_locations"],
                      "elapsed_seconds": result["elapsed_seconds"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
