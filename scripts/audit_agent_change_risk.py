"""Read-only, repeatable change inventory; complexity is NOT a latency score.

Only src, Git metadata and docs/design|operations are read. No application
imports, environment files, user data, logs, model calls or deployment actions.
"""
from __future__ import annotations

import argparse
import ast
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding='utf-8').stdout


def inventory(root, end, days):
    start = end - timedelta(days=days - 1)
    commits = []
    log = git(root, 'log', f'--since={start.isoformat()}T00:00:00+08:00',
              f'--until={end.isoformat()}T23:59:59+08:00',
              '--format=%H%x09%aI%x09%cI%x09%s')
    for line in log.splitlines():
        sha, authored, committed, subject = line.split('\t', 3)
        stats = git(root, 'show', '--format=', '--numstat', sha)
        changes = []
        for entry in stats.splitlines():
            added, deleted, path = entry.split('\t', 2)
            changes.append({'path': path, 'added': int(added) if added != '-' else None,
                            'deleted': int(deleted) if deleted != '-' else None})
        commits.append({'sha': sha, 'authored': authored, 'committed': committed,
                        'subject': subject, 'files': len(changes),
                        'added': sum(c['added'] or 0 for c in changes),
                        'deleted': sum(c['deleted'] or 0 for c in changes), 'changes': changes})
    modules, errors = [], []
    for path in sorted((root / 'src').rglob('*.py')):
        if '__pycache__' in path.parts:
            continue
        raw = path.read_bytes()
        try:
            source = raw.decode('utf-8-sig')
            tree = ast.parse(source)
        except (UnicodeError, SyntaxError) as error:
            errors.append({'path': path.relative_to(root).as_posix(), 'type': type(error).__name__})
            continue
        functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        modules.append({'path': path.relative_to(root).as_posix(), 'sha256': hashlib.sha256(raw).hexdigest(),
                        'lines': len(source.splitlines()), 'functions': len(functions),
                        'longest': sorted([{'name': n.name, 'line': n.lineno,
                                            'lines': n.end_lineno - n.lineno + 1} for n in functions],
                                          key=lambda f: f['lines'], reverse=True)[:3]})
    documents = []
    terms = {'rollback': r'回退|回滚|rollback', 'failure': r'失败|缺陷|bug',
             'timing': r'超时|耗时|latency|卡顿', 'fixture': r'夹具|虚拟时钟|fixture',
             'not_deployed': r'未部署|未上线'}
    for folder in ('design', 'operations'):
        for path in sorted((root / 'docs' / folder).glob('*.md')):
            raw = path.read_bytes()
            content = raw.decode('utf-8-sig')
            # Prefer declared header date; filenames without separators also occur.
            found = re.findall(r'20\d{2}-\d{2}-\d{2}', path.stem + '\n' + content[:2500])
            dates = [d for d in found if start.isoformat() <= d <= end.isoformat()]
            compact = re.search(r'(20\d{2})(\d{2})(\d{2})', path.stem)
            if compact:
                named = '-'.join(compact.groups())
                if start.isoformat() <= named <= end.isoformat():
                    dates.append(named)
            documents.append({'path': path.relative_to(root).as_posix(),
                              'sha256': hashlib.sha256(raw).hexdigest(),
                              'in_window_header_or_name': bool(dates),
                              'dates': sorted(set(dates)),
                              'keyword_line_hits': {label: sum(bool(re.search(pattern, line, re.I))
                                                              for line in content.splitlines())
                                                    for label, pattern in terms.items()}})
    return {'schema_version': 1, 'captured_utc': datetime.now(timezone.utc).isoformat(),
            'window': {'start': start.isoformat(), 'end': end.isoformat(), 'timezone': 'Asia/Shanghai'},
            'head': git(root, 'rev-parse', 'HEAD').strip(), 'commits': commits,
            'modules': sorted(modules, key=lambda m: m['lines'], reverse=True), 'parse_errors': errors,
            'documents': documents,
            'warnings': ['Commit dates do not date uncommitted development or production deployment.',
                         'Document hits are search leads, not independent incident counts.',
                         'Complexity and churn are not measured request latency.',
                         'Window membership is a header/filename heuristic; review undated records manually.',
                         'PR data must be collected independently from GitHub.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--end', type=date.fromisoformat, required=True)
    parser.add_argument('--days', type=int, default=30)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.days <= 366:
        parser.error('--days must be between 1 and 366')
    result = inventory(args.root.resolve(), args.end, args.days)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'commits': len(result['commits']), 'modules': len(result['modules']),
                      'documents': len(result['documents']), 'parse_errors': result['parse_errors']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
