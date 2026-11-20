"""Print a read-only legacy execution downgrade snapshot; never start or stop apps."""
from pathlib import Path
import argparse
import json
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, help='Explicit SQLite state path; no environment/default production path')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
    from server.execution_downgrade import legacy_execution_probe
    report = legacy_execution_probe(args.database)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report['status'] == 'no_recorded_protocol_data' else 2


if __name__ == '__main__':
    raise SystemExit(main())
