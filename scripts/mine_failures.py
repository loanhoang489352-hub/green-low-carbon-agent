"""CLI:拉取最近 N 小时对话 + 反馈,挖掘失败点并落盘报告。

用法:
    python scripts/mine_failures.py            # 默认 5 小时
    python scripts/mine_failures.py --hours 24
    python scripts/mine_failures.py --json     # 仅打印到 stdout,不落盘
"""
import argparse
import json
import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

from observability.failure_miner import mine_failures, write_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="挖掘最近对话/反馈里的失败点")
    parser.add_argument("--hours", type=int, default=5, help="回看窗口(小时),默认 5")
    parser.add_argument("--json", action="store_true", help="只打印 JSON,不写文件")
    args = parser.parse_args()

    report = mine_failures(hours=args.hours)
    if not args.json:
        dest = write_report(report)
        print(f"[mine_failures] {report['findings_count']} findings -> {dest}", file=sys.stderr)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
