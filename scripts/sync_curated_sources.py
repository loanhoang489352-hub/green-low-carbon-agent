"""Explicit, bounded knowledge/news sync. Paths are required to prevent accidental production writes.

Example: python scripts/sync_curated_sources.py --db <isolated>/policy.db
         --knowledge-base <isolated>/knowledge_base --force --max-sources 3
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("--knowledge-base", required=True)
    parser.add_argument("--max-sources", type=int, default=3)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--include-basic", action="store_true")
    parser.add_argument("--report")
    parser.add_argument("--source", action="append", help="Only run an exactly named configured source (repeatable)")
    args = parser.parse_args()
    from policy.updater import PolicyUpdater

    base = Path(args.knowledge_base).resolve()
    updater = PolicyUpdater(db_path=args.db, knowledge_base_path=str(base / "policy"))
    if args.source:
        updater.POLICY_SOURCES = [s for s in updater.POLICY_SOURCES if s["name"] in args.source]
        if not updater.POLICY_SOURCES:
            parser.error("No configured source matches --source")
    report = updater.check_updates(force=args.force, max_sources=args.max_sources)
    if args.include_basic:
        from knowledge.updater import KnowledgeUpdater
        common = KnowledgeUpdater(knowledge_base_path=str(base))
        results = common.check_updates(force=args.force)
        report["basic_documents_changed"] = common.process_updates(results)
        report["basic_sources"] = common.get_update_status()["sources"]
    report["freshness"] = updater.get_freshness()
    report["articles"] = updater.get_latest_policies(limit=30)
    report["documents_created"] = len(list(base.rglob("*.md")))
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        path = Path(args.report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(encoded, encoding="utf-8")
    print(encoded)
    return 1 if report.get("status") == "error" or (report.get("errors") and not report["articles"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
