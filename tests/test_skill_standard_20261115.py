import importlib.util
from pathlib import Path
import pytest
import yaml
from skill_market.standard import validate_package

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('name', ['low-carbon-travel', 'profile-intake', 'profile-mining', 'typesafe-ai',
                                 'energy-planning', 'policy-query', 'profile-update'])
def test_real_packages_match_official_format(name):
    assert validate_package(ROOT / 'skills' / name) == []


@pytest.mark.parametrize('front', ['name: wrong\ndescription: ok', 'name: example-skill\ndescription: []',
                                 'name: example-skill\ndescription: ok\nversion: 1',
                                 'name: example-skill\ndescription: ok\nmetadata:\n  version: 1'])
def test_invalid_headers(tmp_path, front):
    directory = tmp_path / 'example-skill'; directory.mkdir()
    (directory / 'SKILL.md').write_text('---\n' + front + '\n---\nInstructions', encoding='utf-8')
    assert validate_package(directory)


def test_optional_directories_not_required(tmp_path):
    directory = tmp_path / 'example-skill'; directory.mkdir()
    (directory / 'SKILL.md').write_text('---\nname: example-skill\ndescription: useful when needed\n---\nInstructions', encoding='utf-8')
    assert validate_package(directory) == []


def test_exports_have_description_and_standard_metadata(tmp_path):
    from agent.skills.builtin import LowCarbonTravelSkill
    skill = LowCarbonTravelSkill()
    path = skill.write_skill_md(tmp_path)
    assert path.parent.name == 'low-carbon-travel'
    assert validate_package(path.parent) == []
    metadata = yaml.safe_load(path.read_text(encoding='utf-8').split('---')[1])
    assert metadata['metadata']['runtime-name'] == skill.name
    assert not (path.parent / 'scripts').exists()
    from skill_market.manifest import SkillManifest
    manifest = SkillManifest.from_dir(path.parent)
    assert manifest.version == skill.version
    assert manifest.category == skill.category
    assert manifest.requires_tools == [t.name for t in skill.tools]


def test_offline_script_positive_and_boundary():
    path = ROOT / 'skills/low-carbon-travel/scripts/check_result.py'
    spec = importlib.util.spec_from_file_location('skill_offline_check', path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    assert module.check({'routes': [{'type': '步行', 'distance': 0}]}) == []
    assert module.check({'routes': [{'type': '步行', 'distance': float('nan')}]})
    assert module.check({'routes': [{'type': '步行', 'distance': True}]})
    assert module.check([])
