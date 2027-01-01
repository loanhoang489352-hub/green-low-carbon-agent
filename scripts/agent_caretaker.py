"""Inspect and advance the local agent caretaker queue.

Only structured issue metadata is printed. Source conversations and feedback
prose are never read by this command.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def _parser() -> argparse.ArgumentParser:
    parser = _JsonArgumentParser(description="Inspect and advance the agent caretaker queue")
    parser.add_argument("--data-dir", type=Path, help="directory containing caretaker and source databases")
    actions = parser.add_subparsers(dest="action", required=True, parser_class=_JsonArgumentParser)

    def subcommand(name: str, help_text: str) -> argparse.ArgumentParser:
        command = actions.add_parser(name, help=help_text)
        command.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
        return command

    scan = subcommand("scan", "collect bounded structured failures")
    scan.add_argument("--hours", type=int, default=168)
    scan.add_argument("--limit", type=int, default=5000)

    status = subcommand("status", "show aggregate queue status")
    status.add_argument("--limit", type=int, default=20)

    inspect = subcommand("inspect", "locate up to five source references for local reproduction")
    inspect.add_argument("issue_key")
    inspect.add_argument("--limit", type=int, default=5)

    for action in ("claim", "resolve", "dismiss"):
        command = subcommand(action, f"{action} a queued issue")
        command.add_argument("issue_key")
        if action in ("resolve", "dismiss"):
            command.add_argument("--evidence-path", "--evidence", dest="evidence_path", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
        from observability.agent_caretaker import AgentCaretaker

        caretaker = AgentCaretaker(data_dir=args.data_dir)
        if args.action == "scan":
            result = caretaker.scan(hours=args.hours, limit=args.limit)
        elif args.action == "status":
            result = caretaker.status(limit=args.limit)
        elif args.action == "inspect":
            result = caretaker.inspect(args.issue_key, limit=args.limit)
        else:
            evidence_path = getattr(args, "evidence_path", None)
            result = caretaker.transition(
                args.issue_key, args.action,
                evidence_path=str(evidence_path) if evidence_path is not None else None,
            )
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except ValueError:
        error = "invalid_input"
    except (OSError, RuntimeError):
        error = "caretaker_unavailable"
    except Exception:
        error = "caretaker_failed"
    print(json.dumps({"ok": False, "error": error}, ensure_ascii=False), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
