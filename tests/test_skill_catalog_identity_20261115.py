from copy import deepcopy
import pytest

from skill_market.catalog import SkillCatalog


def catalog(monkeypatch, **groups):
    obj=SkillCatalog.__new__(SkillCatalog)
    for scope in ('builtin','system','local','installed','remote'):
        monkeypatch.setattr(obj,scope+'_entries',lambda *args,_s=scope,**kwargs:deepcopy(groups.get(_s,[])))
    return obj


def entry(name, scope, **extra):
    return {'name':name,'scope':scope,'version':'1.0.0','source':scope+':'+name,**extra}


def test_same_skill_four_sources_is_one_manageable_card(monkeypatch):
    groups={s:[entry('sample',s,enabled=s!='installed')] for s in ('builtin','local','installed','remote')}
    obj=catalog(monkeypatch,**groups)
    result=obj.all_entries()
    assert len(result)==1
    assert result[0]['scope']=='installed' and result[0]['enabled'] is False
    assert {v['scope'] for v in result[0]['origins']}==set(groups)
    assert result[0]['entry_id']
    assert all(len(obj.all_entries(scope=s))==1 for s in groups)


@pytest.mark.parametrize('runtime,package',[('low_carbon_travel','low-carbon-travel'),('profile_intake','profile-intake'),('profile_mining','profile-mining')])
def test_verified_first_party_aliases_merge(monkeypatch,runtime,package):
    obj=catalog(monkeypatch,builtin=[entry(runtime,'builtin')],local=[entry(package,'local')])
    assert len(obj.all_entries())==1
    assert len(obj.all_entries()[0]['origins'])==2


def test_unknown_hyphen_and_underscore_names_stay_distinct(monkeypatch):
    obj=catalog(monkeypatch,local=[entry('unrelated-a','local'),entry('unrelated_a','local')])
    assert len(obj.all_entries())==2


def test_source_identity_stable_search_uses_merged_card(monkeypatch):
    obj=catalog(monkeypatch,builtin=[entry('demo','builtin',description='carbon')],remote=[entry('demo','remote',description='carbon')])
    first=obj.search('carbon')
    assert len(first)==1 and first==obj.search('carbon')
    assert len(obj.search('carbon',scope='remote'))==1


def test_markdown_only_is_documentation_not_executable(tmp_path):
    pkg=tmp_path/'docs';pkg.mkdir();(pkg/'SKILL.md').write_text('---\nname: docs\ndescription: documentation\n---\n',encoding='utf-8')
    result=SkillCatalog.__new__(SkillCatalog)._entry_from_dir('local',pkg)
    assert result['installable'] is False and result['status']=='documentation'


def test_executable_package_remains_installable(tmp_path):
    pkg=tmp_path/'code';pkg.mkdir();(pkg/'SKILL.md').write_text('---\nname: code\ndescription: executable\n---\n',encoding='utf-8');(pkg/'skill.py').write_text('def register(api): pass\n')
    assert SkillCatalog.__new__(SkillCatalog)._entry_from_dir('local',pkg)['installable'] is True


def test_invalid_source_entries_do_not_break_directory(monkeypatch):
    obj=catalog(monkeypatch,remote=[None,{},entry('', 'remote'),entry('valid','remote')])
    assert [e['name'] for e in obj.all_entries()]==['valid']
