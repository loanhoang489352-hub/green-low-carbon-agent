from pathlib import Path
import json

import pytest

from scripts import skill_rsi


def _junit(path, names, failed=False):
    body = ''.join(f'<testcase classname="suite" name="{name}">{"<failure/>" if failed and i == 0 else ""}</testcase>'
                   for i, name in enumerate(names))
    path.write_text('<testsuite>' + body + '</testsuite>', encoding='utf-8')
    return path


def test_skill_rsi_requires_disjoint_independent_success(tmp_path):
    holdout = _junit(tmp_path / 'holdout.xml', ['h1', 'h2', 'h3'])
    regression = _junit(tmp_path / 'regression.xml', ['r1', 'r2', 'r3'])
    review = skill_rsi.evaluate('low-carbon-travel', ['d1', 'd2', 'd3'], holdout,
                                ['suite::h1', 'suite::h2', 'suite::h3'], regression,
                                ['suite::r1', 'suite::r2', 'suite::r3'])
    assert review['status'] == 'verified' and review['candidate_digest']
    with pytest.raises(ValueError, match='disjoint'):
        skill_rsi.evaluate('low-carbon-travel', ['suite::h1', 'd2', 'd3'], holdout,
                           ['suite::h1', 'suite::h2', 'suite::h3'], regression,
                           ['suite::r1', 'suite::r2', 'suite::r3'])
    _junit(regression, ['r1', 'r2', 'r3'], failed=True)
    with pytest.raises(ValueError, match='failing'):
        skill_rsi.evaluate('low-carbon-travel', ['d1', 'd2', 'd3'], holdout,
                           ['suite::h1', 'suite::h2', 'suite::h3'], regression,
                           ['suite::r1', 'suite::r2', 'suite::r3'])


def test_skill_rsi_promotion_has_versioned_rollback(tmp_path, monkeypatch):
    root = tmp_path / 'project'
    config = root / 'config'
    config.mkdir(parents=True)
    (config / 'skill_market_local_reviewed.json').write_text('{"low-carbon-travel":"old"}', encoding='utf-8')
    pkg = root / 'skills' / 'low-carbon-travel'
    pkg.mkdir(parents=True)
    (pkg / 'SKILL.md').write_text('---\nname: low-carbon-travel\ndescription: route advice\n---\n', encoding='utf-8')
    (pkg / 'skill.py').write_text('def register(api): pass\n', encoding='utf-8')
    holdout = _junit(tmp_path / 'holdout.xml', ['h1', 'h2', 'h3'])
    regression = _junit(tmp_path / 'regression.xml', ['r1', 'r2', 'r3'])
    digest = skill_rsi.compute_checksum(pkg)
    monkeypatch.setattr(skill_rsi, 'ROOT', root)
    review = {'name': 'low-carbon-travel', 'candidate_digest': digest,
              'tested_candidate_digest': digest, 'test_execution': 'local_isolated',
              'version': '1.0.0', 'status': 'verified', 'discovery_ids': ['d1', 'd2', 'd3'],
              'holdout': skill_rsi._passed_cases(holdout, ['suite::h1', 'suite::h2', 'suite::h3']),
              'regression': skill_rsi._passed_cases(regression, ['suite::r1', 'suite::r2', 'suite::r3'])}
    with pytest.raises(ValueError, match='source-bound'):
        skill_rsi.promote({**review, 'test_execution': 'imported_report'}, tmp_path / 'records')
    record = skill_rsi.promote(review, tmp_path / 'records')
    assert json.loads((config / 'skill_market_local_reviewed.json').read_text())['low-carbon-travel'] == digest
    assert json.loads(record.read_text())['previous_digest'] == 'old'
    assert skill_rsi.rollback(record) == 'old'


def test_skill_rsi_run_binds_both_suites_to_unchanged_candidate(tmp_path, monkeypatch):
    directories = set()
    def run(selectors, report_path, isolated_data):
        assert isolated_data not in directories
        directories.add(isolated_data)
        names = ['suite::' + selector.split('::')[-1] for selector in selectors]
        _junit(report_path, [name.removeprefix('suite::') for name in names])
        return names
    monkeypatch.setattr(skill_rsi, '_run_suite', run)
    review = skill_rsi.run_candidate_suites('low-carbon-travel', ['d1', 'd2', 'd3'],
        ['tests/a.py::h1', 'tests/a.py::h2', 'tests/a.py::h3'],
        ['tests/b.py::r1', 'tests/b.py::r2', 'tests/b.py::r3'], tmp_path)
    assert review['test_execution'] == 'local_isolated'
    assert review['tested_candidate_digest'] == review['candidate_digest']
    assert review['holdout']['report_sha256'] != review['regression']['report_sha256']


def test_reject_renamed_copy_of_same_suite(tmp_path):
    first = _junit(tmp_path / 'one.xml', ['a', 'b', 'c', 'd', 'e', 'f'])
    second = tmp_path / 'two.xml'
    second.write_bytes(first.read_bytes())
    with pytest.raises(ValueError, match='independent'):
        skill_rsi.evaluate('low-carbon-travel', ['d1','d2','d3'], first,
                           ['suite::a','suite::b','suite::c'], second,
                           ['suite::d','suite::e','suite::f'])
