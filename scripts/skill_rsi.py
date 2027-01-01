"""Evaluate a local skill revision on disjoint JUnit suites before admission.

No user prose, provider payload or location enters the review record. The
candidate is an existing first-party package; this tool never generates code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone
from uuid import uuid4
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from skill_market.manifest import SkillManifest, compute_checksum
from skill_market.quality import PUBLIC_LOCAL_SKILLS, assess_local_package


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _passed_cases(report_path, names):
    path = Path(report_path).resolve()
    if not path.is_file() or path.stat().st_size > 8_000_000:
        raise ValueError('missing or oversized JUnit report')
    root = ET.parse(path).getroot()
    cases = {}
    for case in root.iter('testcase'):
        key = f"{case.get('classname', '')}::{case.get('name', '')}"
        cases.setdefault(key, []).append(case)
        if case.find('failure') is not None or case.find('error') is not None:
            raise ValueError('JUnit report contains a failing test')
    for name in names:
        found = cases.get(name, [])
        if len(found) != 1 or found[0].find('skipped') is not None:
            raise ValueError('selected test missing, duplicated or skipped: ' + name)
    return {'report_path': str(path), 'report_sha256': _sha(path), 'cases': sorted(names)}


def evaluate(name, discovery_ids, holdout_report, holdout_cases, regression_report, regression_cases):
    if name not in PUBLIC_LOCAL_SKILLS:
        raise ValueError('skill is not in the first-party product scope')
    pkg = (ROOT / 'skills' / name).resolve()
    if pkg.parent != (ROOT / 'skills').resolve() or pkg.is_symlink():
        raise ValueError('candidate must be one direct repository product package')
    problems = assess_local_package(pkg, check_review=False)
    if problems:
        raise ValueError('static quality gate failed: ' + ','.join(problems))
    discovery = set(discovery_ids)
    holdout = set(holdout_cases)
    regression = set(regression_cases)
    if min(len(discovery), len(holdout), len(regression)) < 3 or discovery & holdout or discovery & regression or holdout & regression:
        raise ValueError('three disjoint discovery, holdout and old-success cases required')
    if any(not isinstance(case, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}', case) for case in discovery):
        raise ValueError('discovery IDs must be opaque identifiers')
    if Path(holdout_report).resolve() == Path(regression_report).resolve():
        raise ValueError('independent test reports required')
    validator = ROOT / 'skills' / '.system' / 'skill-creator' / 'scripts' / 'quick_validate.py'
    if assess_local_package(validator.parents[1], system=True):
        raise ValueError('system skill-creator source drift')
    result = subprocess.run([sys.executable, str(validator), str(pkg)], cwd=ROOT,
                            capture_output=True, text=True, timeout=20, check=False)
    if result.returncode:
        raise ValueError('skill-creator validation failed')
    holdout_result = _passed_cases(holdout_report, holdout)
    regression_result = _passed_cases(regression_report, regression)
    if holdout_result['report_sha256'] == regression_result['report_sha256']:
        raise ValueError('independent test reports required')
    manifest = SkillManifest.from_dir(pkg)
    return {'name': name, 'version': manifest.version, 'candidate_digest': compute_checksum(pkg),
            'discovery_ids': sorted(discovery),
            'holdout': holdout_result,
            'regression': regression_result,
            'validated_at': datetime.now(timezone.utc).isoformat(), 'status': 'verified'}


def _run_suite(selectors, report_path, isolated_data):
    if len(set(selectors)) < 3 or any(not isinstance(node, str) or not node.startswith('tests/')
                                      or '..' in node or not 1 <= len(node) <= 240 for node in selectors):
        raise ValueError('at least three bounded repository test selectors required')
    environment = os.environ.copy()
    for key in ('DATA_DIR', 'ENV_FILE', 'API_KEY', 'OPENAI_API_KEY', 'DEEPSEEK_API_KEY', 'MINIMAX_API_KEY'):
        environment.pop(key, None)
    environment.update(DATA_DIR=str(isolated_data), ENV='test', LLM_MOCK='true',
                       HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    result = subprocess.run([sys.executable, '-m', 'pytest', *selectors, '-q', '-p', 'no:cacheprovider',
                             '--junitxml', str(report_path)], cwd=ROOT, env=environment,
                            capture_output=True, text=True, timeout=600, check=False)
    if result.returncode or not report_path.is_file():
        raise ValueError('independent test suite failed')
    root = ET.parse(report_path).getroot()
    names = [f"{case.get('classname', '')}::{case.get('name', '')}" for case in root.iter('testcase')]
    if len(names) < 3 or len(set(names)) != len(names):
        raise ValueError('test suite has fewer than three unique cases')
    _passed_cases(report_path, names)
    return names


def run_candidate_suites(name, discovery_ids, holdout_selectors, regression_selectors, record_dir):
    """Run both suites on this source snapshot and bind the reports to its digest."""
    if set(holdout_selectors) & set(regression_selectors):
        raise ValueError('holdout and old-success selectors must be disjoint')
    pkg = ROOT / 'skills' / name
    before = compute_checksum(pkg)
    folder = Path(record_dir).resolve() / ('run-' + uuid4().hex)
    folder.mkdir(parents=True, exist_ok=False)
    holdout_report, regression_report = folder / 'holdout.xml', folder / 'regression.xml'
    holdout = _run_suite(holdout_selectors, holdout_report, folder / 'holdout-data')
    regression = _run_suite(regression_selectors, regression_report, folder / 'regression-data')
    if compute_checksum(pkg) != before:
        raise ValueError('candidate changed during independent tests')
    review = evaluate(name, discovery_ids, holdout_report, holdout, regression_report, regression)
    if review['candidate_digest'] != before:
        raise ValueError('candidate changed after independent tests')
    review.update(test_execution='local_isolated', tested_candidate_digest=before,
                  holdout_selectors=sorted(holdout_selectors), regression_selectors=sorted(regression_selectors))
    return review


def promote(review, record_dir):
    """Atomically switch the catalog digest; caller still owns managed release."""
    name = review.get('name')
    pkg = ROOT / 'skills' / str(name)
    discovered = set(review.get('discovery_ids') or [])
    holdout = set((review.get('holdout') or {}).get('cases') or [])
    regression = set((review.get('regression') or {}).get('cases') or [])
    if (name not in PUBLIC_LOCAL_SKILLS or review.get('status') != 'verified'
            or review.get('test_execution') != 'local_isolated'
            or review.get('candidate_digest') != review.get('tested_candidate_digest')
            or review.get('candidate_digest') != compute_checksum(pkg)
            or review.get('version') != SkillManifest.from_dir(pkg).version
            or assess_local_package(pkg, check_review=False)
            or min(len(discovered), len(holdout), len(regression)) < 3
            or discovered & holdout or discovered & regression or holdout & regression):
        raise ValueError('candidate lacks source-bound independent verification')
    if (review['holdout'].get('report_sha256') == review['regression'].get('report_sha256')
            or review['holdout'].get('report_path') == review['regression'].get('report_path')):
        raise ValueError('independent test reports required')
    for group in ('holdout', 'regression'):
        evidence = review[group]
        try:
            path = Path(evidence['report_path']).resolve()
            if _sha(path) != evidence['report_sha256']:
                raise ValueError('report changed')
            _passed_cases(path, evidence['cases'])
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise ValueError('test evidence is unavailable or changed') from error
    config = ROOT / 'config' / 'skill_market_local_reviewed.json'
    current = json.loads(config.read_text(encoding='utf-8'))
    if not isinstance(current, dict):
        raise ValueError('invalid active review config')
    previous = current.get(name)
    review = {**review, 'previous_digest': previous, 'status': 'active'}
    record_dir = Path(record_dir).resolve()
    record_dir.mkdir(parents=True, exist_ok=True)
    record = record_dir / (name + '-' + review['candidate_digest'][:16] + '.json')
    if record.exists():
        raise ValueError('review record already exists')
    payload = json.dumps(review, ensure_ascii=False, indent=2) + '\n'
    record.write_text(payload, encoding='utf-8')
    current[name] = review['candidate_digest']
    pending = config.with_suffix('.json.tmp')
    try:
        pending.write_text(json.dumps(current, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(pending, config)
    except Exception:
        record.unlink(missing_ok=True)
        pending.unlink(missing_ok=True)
        raise
    return record


def rollback(record_path):
    review = json.loads(Path(record_path).read_text(encoding='utf-8'))
    config = ROOT / 'config' / 'skill_market_local_reviewed.json'
    current = json.loads(config.read_text(encoding='utf-8'))
    name = review['name']
    if current.get(name) != review['candidate_digest']:
        raise ValueError('active digest changed; refuse stale rollback')
    if review.get('previous_digest'):
        current[name] = review['previous_digest']
    else:
        current.pop(name, None)
    pending = config.with_suffix('.json.tmp')
    pending.write_text(json.dumps(current, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(pending, config)
    return current.get(name)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Evidence-gated local skill revision')
    sub = parser.add_subparsers(dest='action', required=True)
    review = sub.add_parser('evaluate')
    review.add_argument('--name', required=True)
    review.add_argument('--discovery-id', action='append', required=True)
    review.add_argument('--holdout-report')
    review.add_argument('--holdout-case', action='append')
    review.add_argument('--regression-report')
    review.add_argument('--regression-case', action='append')
    review.add_argument('--holdout-test', action='append', help='pytest node ID, run in isolated data directory')
    review.add_argument('--regression-test', action='append', help='pytest node ID, run in isolated data directory')
    review.add_argument('--promote', action='store_true')
    review.add_argument('--record-dir', default=str(ROOT / 'data-dev' / 'skill_rsi'))
    undo = sub.add_parser('rollback')
    undo.add_argument('--record', required=True)
    args = parser.parse_args(argv)
    if args.action == 'rollback':
        print(json.dumps({'restored_digest': rollback(args.record)}))
        return
    if args.holdout_test or args.regression_test:
        result = run_candidate_suites(args.name, args.discovery_id, args.holdout_test or [],
                                      args.regression_test or [], args.record_dir)
    else:
        if not all((args.holdout_report, args.regression_report, args.holdout_case, args.regression_case)):
            raise ValueError('both existing JUnit reports and selected cases required')
        result = evaluate(args.name, args.discovery_id, args.holdout_report, args.holdout_case,
                          args.regression_report, args.regression_case)
    if args.promote:
        result['record'] = str(promote(result, args.record_dir))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
