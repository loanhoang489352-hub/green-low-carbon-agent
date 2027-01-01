from pathlib import Path

from skill_market.quality import assess_local_package, reviewed_remote
from skill_market.catalog import SkillCatalog


ROOT = Path(__file__).resolve().parents[1]


def test_public_market_only_admits_curated_executable_product_package():
    entries = SkillCatalog.__new__(SkillCatalog).local_entries()
    assert [entry['name'] for entry in entries] == ['low-carbon-travel']
    assert entries[0]['installable'] is True
    assert assess_local_package(ROOT / 'skills' / 'energy-planning') == ['not_curated_for_product', 'missing_runtime_entry']
    assert assess_local_package(ROOT / '.agents' / 'skills' / 'low_carbon_travel')


def test_pinned_system_skill_is_read_only_and_detects_drift(tmp_path):
    source = ROOT / 'skills' / '.system' / 'skill-creator'
    assert assess_local_package(source, system=True) == []
    entries = SkillCatalog.__new__(SkillCatalog).system_entries()
    assert [entry['name'] for entry in entries] == ['skill-creator']
    assert entries[0]['status'] == 'guidance' and entries[0]['installable'] is False
    altered = tmp_path / 'skill-creator'
    altered.mkdir()
    (altered / 'SKILL.md').write_bytes((source / 'SKILL.md').read_bytes() + b'\n')
    assert 'system_source_drift' in assess_local_package(altered, system=True)


def test_remote_requires_local_review_of_exact_version_and_digest():
    item = {'name': 'sample', 'version': '1.0.0', 'description': 'sample skill',
            'source': 'gh:example/sample', 'sha256': 'a' * 64}
    assert not reviewed_remote(item, {})
    assert reviewed_remote(item, {'sample@1.0.0': 'a' * 64})
    assert not reviewed_remote({**item, 'sha256': 'b' * 64}, {'sample@1.0.0': 'a' * 64})
