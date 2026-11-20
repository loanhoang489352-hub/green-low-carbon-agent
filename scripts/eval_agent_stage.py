"""Check local task observations without importing an agent or contacting a provider."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from evaluation.agent_stage import EvidenceInvalid, evaluate, source_binding


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--specification', type=Path, required=True)
    parser.add_argument('--observations', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    try:
        specification = json.loads(args.specification.read_text(encoding='utf-8'))
        evidence = json.loads(args.observations.read_text(encoding='utf-8'))
        report = evaluate(specification, evidence, source_binding(args.root, specification))
    except (EvidenceInvalid, OSError, ValueError, TypeError, KeyError, RecursionError):
        failed = {'code': 'INVALID_STAGE_EVIDENCE', 'contract_passed': False, 'release_eligible': False}
        try:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(failed), encoding='utf-8')
        except OSError:
            pass
        print(json.dumps(failed))
        return 2
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps({key: report[key] for key in ('scope', 'contract_passed', 'release_eligible', 'metrics')}))
    return 0 if report['contract_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
