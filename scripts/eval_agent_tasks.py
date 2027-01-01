"""Repeat isolated cross-domain Agent regressions and report task-level reliability.

The bundled manifest is developer regression evidence, never an independent holdout.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from uuid import uuid4
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / 'tests/eval/agent_task_regression_v1.json'
NODEID = re.compile(r'^tests/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.py::test_[A-Za-z0-9_]+$')


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_manifest(path: Path) -> dict:
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or not isinstance(data.get('cases'), list) or not data['cases']:
        raise ValueError('invalid Agent task manifest schema')
    if data.get('label_status') != 'developer_regression_not_independent_holdout':
        raise ValueError('this runner accepts only openly labeled developer regression cases')
    seen = set()
    seen_nodes = set()
    for case in data['cases']:
        case_id, nodeid = case.get('case_id'), case.get('nodeid')
        if not isinstance(case_id, str) or not re.fullmatch(r'[a-z][a-z0-9_]{2,60}', case_id):
            raise ValueError('invalid case_id')
        if case_id in seen:
            raise ValueError('duplicate case_id: ' + case_id)
        seen.add(case_id)
        if not isinstance(nodeid, str) or not NODEID.fullmatch(nodeid):
            raise ValueError('unsafe or invalid test nodeid: ' + str(nodeid))
        if nodeid in seen_nodes:
            raise ValueError('duplicate test nodeid: ' + nodeid)
        seen_nodes.add(nodeid)
        source = (ROOT / nodeid.split('::', 1)[0]).resolve()
        if not source.is_relative_to((ROOT / 'tests').resolve()) or not source.is_file():
            raise ValueError('test source missing or outside tests: ' + nodeid)
        if case.get('tier') not in ('contract', 'integration') or not case.get('domain'):
            raise ValueError('case tier/domain missing: ' + case_id)
    return data


def read_junit(path: Path) -> tuple[int, str | None]:
    if not path.is_file():
        return 0, 'junit_missing'
    root = ElementTree.parse(path).getroot()
    cases = root.findall('.//testcase')
    if len(cases) != 1:
        return len(cases), 'expected_one_test_case'
    for tag in ('failure', 'error', 'skipped'):
        if cases[0].find(tag) is not None:
            return 1, tag
    return 1, None


def percentile95(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, (95 * len(ordered) + 99) // 100 - 1)]


def summarize(rows: list[dict], case_count: int, repeats: int) -> dict:
    by_case = {}
    for row in rows:
        by_case.setdefault(row['case_id'], []).append(row)
    pass_k = sum(len(items) == repeats and all(item['passed'] for item in items)
                 for items in by_case.values())
    durations = [row['process_ms'] for row in rows]
    return {
        'cases': case_count, 'repeats': repeats, 'attempts': len(rows),
        'passed_attempts': sum(row['passed'] for row in rows),
        'pass_k_cases': pass_k,
        'pass_k_rate': pass_k / case_count,
        'p95_test_process_ms': percentile95(durations),
        'median_test_process_ms': round(statistics.median(durations)) if durations else None,
        'external_model_tool_cost': 'not_measured',
        'user_visible_latency': 'not_measured',
        'first_failure_stage': 'not_instrumented',
    }


def run_case(case: dict, iteration: int, output: Path, timeout: int) -> dict:
    case_dir = output / case['case_id'] / f'run-{iteration}'
    case_dir.mkdir(parents=True, exist_ok=False)
    xml = case_dir / 'junit.xml'
    data_dir = case_dir / 'data'
    data_dir.mkdir()
    command = [sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
               '--basetemp', str(case_dir / 'pytest-tmp'), '--junitxml', str(xml), case['nodeid']]
    env = os.environ.copy()
    env['DATA_DIR'] = str(data_dir)
    env['PYTHONPATH'] = str(ROOT / 'src') + os.pathsep + env.get('PYTHONPATH', '')
    start = time.perf_counter()
    try:
        process = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                                 text=True, encoding='utf-8', errors='replace', timeout=timeout, check=False)
        exit_code = process.returncode
        log = process.stdout + '\n' + process.stderr
        timed_out = False
    except subprocess.TimeoutExpired as error:
        exit_code = 124
        log = (error.stdout or b'').decode('utf-8', 'replace') if isinstance(error.stdout, bytes) else (error.stdout or '')
        timed_out = True
    elapsed = round((time.perf_counter() - start) * 1000)
    (case_dir / 'pytest-output.txt').write_text(log, encoding='utf-8')
    count, junit_failure = read_junit(xml)
    passed = exit_code == 0 and count == 1 and junit_failure is None
    return {
        'case_id': case['case_id'], 'domain': case['domain'], 'tier': case['tier'],
        'iteration': iteration, 'passed': passed, 'exit_code': exit_code,
        'test_count': count, 'failure_kind': 'timeout' if timed_out else junit_failure,
        'process_ms': elapsed, 'junit': str(xml.relative_to(output)),
        'log': str((case_dir / 'pytest-output.txt').relative_to(output)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--timeout', type=int, default=120)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if not 1 <= args.repeat <= 10 or not 5 <= args.timeout <= 600:
        parser.error('repeat must be 1..10 and timeout 5..600 seconds')
    manifest_path = args.manifest.resolve()
    manifest = load_manifest(manifest_path)
    output = (args.output or (ROOT / '.dev-run' / ('agent-task-eval-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:6]))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    source_paths = {case['nodeid'].split('::', 1)[0] for case in manifest['cases']}
    source_paths |= {'scripts/eval_agent_tasks.py', 'src/agent/domain_execution.py', 'src/agent/travel/plan_check.py',
                     'src/agent/energy/handler.py', 'src/agent/context_pack.py', 'src/agent/experience.py'}
    report = {
        'schema_version': 1, 'created_at': datetime.now(timezone.utc).isoformat(),
        'label_status': manifest['label_status'], 'scope': 'offline_developer_regression',
        'manifest_sha256': digest(manifest_path),
        'source_sha256': {name: digest(ROOT / name) for name in sorted(source_paths)},
        'cases': manifest['cases'], 'runs': [], 'status': 'running',
    }
    report_path = output / 'report.json'
    for case in manifest['cases']:
        for iteration in range(1, args.repeat + 1):
            row = run_case(case, iteration, output, args.timeout)
            report['runs'].append(row)
            report['summary'] = summarize(report['runs'], len(manifest['cases']), args.repeat)
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(f"{case['case_id']} {iteration}/{args.repeat}: {'PASS' if row['passed'] else 'FAIL'} {row['process_ms']}ms", flush=True)
    report['status'] = 'passed' if report['summary']['pass_k_cases'] == len(manifest['cases']) else 'failed'
    report['completed_at'] = datetime.now(timezone.utc).isoformat()
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': report['status'], 'report': str(report_path),
                      'summary': report['summary']}, ensure_ascii=False), flush=True)
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
