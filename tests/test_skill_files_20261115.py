from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from skill_market.files import SkillFiles, FileBrowseError, MAX_BYTES

ENTRY='skill-'+'a'*24


@pytest.fixture
def browser(tmp_path):
    root=tmp_path/'project';pkg=root/'skills'/'sample';pkg.mkdir(parents=True)
    (pkg/'SKILL.md').write_text('---\nname: sample\n---\n合成技能说明',encoding='utf-8')
    (pkg/'scripts').mkdir();(pkg/'scripts/a.py').write_text('raise RuntimeError("never execute")',encoding='utf-8')
    origin={'scope':'local','name':'sample','version':'1.0.0','source':'local:skills/sample'}
    entry={'entry_id':ENTRY,**origin,'origins':[origin]}
    class Catalog:
        def all_entries(self):return [deepcopy(entry)]
    obj=SkillFiles(Catalog(),root,root/'installed')
    return obj,pkg,entry


def read_first(obj):
    tree=obj.inventory(ENTRY);f=tree['files'][0]
    return obj.read(ENTRY,tree['origin_id'],f['path'],f['sha256'])


def test_tree_read_utf8_and_nested_source_without_execution(browser):
    obj,pkg,_=browser;tree=obj.inventory(ENTRY)
    assert [f['path'] for f in tree['files']]==['SKILL.md','scripts/a.py']
    result=read_first(obj);assert result['content'].endswith('合成技能说明') and result['read_only']
    assert result['sha256']==hashlib.sha256((pkg/'SKILL.md').read_bytes()).hexdigest()
    assert str(pkg) not in json.dumps(tree) and 'local:' not in json.dumps(tree)


@pytest.mark.parametrize('name',['.env','.env.prod','credentials.json','secrets.json','private.key','accounts.db','cache.pyc'])
def test_secrets_and_runtime_files_are_not_exposed(browser,name):
    obj,pkg,_=browser;(pkg/name).write_text('synthetic-secret')
    assert name not in [f['path'] for f in obj.inventory(ENTRY)['files']]


@pytest.mark.parametrize('path',['../SKILL.md','/SKILL.md','C:/private','scripts\\a.py','scripts/../SKILL.md','a//b','./SKILL.md','%2e%2e/private','x\x00y','.env'])
def test_path_traversal_and_secret_names_rejected(browser,path):
    obj,_,_=browser
    with pytest.raises(FileBrowseError) as error:obj.read(ENTRY,'',path,'a'*64)
    assert error.value.status==400


def test_changed_file_cannot_be_read_under_old_revision(browser):
    obj,pkg,_=browser;tree=obj.inventory(ENTRY);f=tree['files'][0];(pkg/f['path']).write_text('changed')
    with pytest.raises(FileBrowseError) as error:obj.read(ENTRY,tree['origin_id'],f['path'],f['sha256'])
    assert error.value.status==409


def test_deleted_file_and_unknown_origin_rejected(browser):
    obj,pkg,_=browser;tree=obj.inventory(ENTRY);f=tree['files'][0];(pkg/f['path']).unlink()
    with pytest.raises(FileBrowseError) as error:obj.read(ENTRY,tree['origin_id'],f['path'],f['sha256'])
    assert error.value.status==404
    with pytest.raises(FileBrowseError) as error:obj.inventory(ENTRY,'other-origin')
    assert error.value.status==404


def test_binary_and_oversized_files_have_metadata_without_content(browser):
    obj,pkg,_=browser;(pkg/'icon.png').write_bytes(b'\x89PNG\x00');(pkg/'huge.md').write_bytes(b'x'*(MAX_BYTES+1))
    tree=obj.inventory(ENTRY)
    for name,status in [('icon.png',415),('huge.md',413)]:
        f=next(f for f in tree['files'] if f['path']==name);assert f['previewable'] is False
        with pytest.raises(FileBrowseError) as error:obj.read(ENTRY,tree['origin_id'],name,f['sha256'] or 'a'*64)
        assert error.value.status==status


def test_linked_file_is_never_in_inventory(browser,monkeypatch):
    import skill_market.files as module
    obj,pkg,_=browser;monkeypatch.setattr(module,'_reparse',lambda p:p.name=='a.py')
    assert [f['path'] for f in obj.inventory(ENTRY)['files']]==['SKILL.md']


def test_package_root_outside_allowlist_refused(browser):
    obj,_,entry=browser;entry['origins'][0]['source']='local:'+str(obj.project/'private')
    with pytest.raises(FileBrowseError) as error:obj.inventory(ENTRY)
    assert error.value.status==403


def test_remote_is_honest_unavailable_and_links_to_public_source(browser):
    obj,_,entry=browser;entry['origins']=[{'scope':'remote','name':'sample','version':'2','source':'gh:owner/repo/skills/sample@main'}]
    result=obj.inventory(ENTRY)
    assert result['available'] is False and result['files']==[]
    assert result['source_url']=='https://github.com/owner/repo/tree/main/skills/sample'


def test_installed_version_root_and_revision_binding(browser,monkeypatch):
    from skill_market import store
    obj,_,entry=browser;root=obj.installed/'sample';root.mkdir(parents=True);(root/'SKILL.md').write_text('v2')
    entry['origins'].insert(0,{'scope':'installed','name':'sample','version':'2','source':'gh:owner/repo'})
    record={'path':str(root),'version':'2','source':'gh:owner/repo'};monkeypatch.setattr(store,'get_install',lambda n:record)
    assert read_first(obj)['content']=='v2'
    record['version']='3'
    with pytest.raises(FileBrowseError) as error:obj.inventory(ENTRY)
    assert error.value.status==409


def test_builtin_only_exposes_actual_definition_file(browser):
    obj,_,entry=browser;source=obj.project/'src/agent/skills/builtin.py';source.parent.mkdir(parents=True);source.write_text('# built in')
    entry['origins']=[{'scope':'builtin','name':'sample','version':'1','source':'builtin'}];obj.builtin_resolver=lambda name:source
    tree=obj.inventory(ENTRY);assert [f['path'] for f in tree['files']]==['builtin.py']
    assert read_first(obj)['content']=='# built in'


def test_truncated_inventory_admits_missing_files(browser,monkeypatch):
    import skill_market.files as module
    obj,_,_=browser;monkeypatch.setattr(module,'MAX_FILES',1)
    result=obj.inventory(ENTRY);assert result['truncated'] and len(result['files'])==1


def test_file_routes_require_login_before_access(monkeypatch):
    import skill_market.files as module
    from server.router import RouterRegistry
    from server.routers.skills import register_skill_market_routes
    from server.errors import APIError
    registry=RouterRegistry();register_skill_market_routes(registry)
    class Handler:current_user={}
    monkeypatch.setattr(module,'SkillFiles',lambda:pytest.fail('unauthenticated file access'))
    for path in ['/api/skills/files','/api/skills/file']:
        handler=Handler();handler.path=path
        with pytest.raises(APIError) as error:registry.find('GET',path).handler(handler)
        assert error.value.status==401


def test_authenticated_routes_project_tree_and_exact_file(browser,monkeypatch):
    import skill_market.files as module
    from server.router import RouterRegistry
    from server.routers.skills import register_skill_market_routes
    from urllib.parse import urlencode
    obj,_,_=browser;monkeypatch.setattr(module,'SkillFiles',lambda:obj)
    registry=RouterRegistry();register_skill_market_routes(registry)
    class Handler:
        current_user={'user_id':'synthetic-owner'}
        def send_json(self,value):self.result=value
    h=Handler();h.path='/api/skills/files?'+urlencode({'entry_id':ENTRY})
    registry.find('GET','/api/skills/files').handler(h);tree=h.result;f=tree['files'][0]
    h.path='/api/skills/file?'+urlencode({'entry_id':ENTRY,'origin_id':tree['origin_id'],'path':f['path'],'sha256':f['sha256']})
    registry.find('GET','/api/skills/file').handler(h)
    assert h.result['content'].endswith('合成技能说明') and h.result['read_only'] is True
