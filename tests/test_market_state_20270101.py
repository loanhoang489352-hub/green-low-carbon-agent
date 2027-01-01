"""Admission, ownership and session authorization on an isolated synthetic catalog."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from server.errors import APIError
from server.router import RouterRegistry
from server.routers.skills import register_skill_market_routes
from skill_market import SkillCatalog, SkillInstaller, catalog, installer, loader, packs, store
from skill_market.manifest import compute_checksum


NAME = 'low-carbon-travel'
HOST = 'low_carbon_travel'


@pytest.fixture
def market(tmp_path, monkeypatch):
    import paths
    from agent import skills
    from agent.skills.skill import SkillExecutor

    for module in (paths, catalog, installer):
        monkeypatch.setattr(module, 'PROJECT_ROOT', tmp_path)
    monkeypatch.setattr(store, 'SKILL_MARKET_DB', tmp_path / 'isolated.db')
    monkeypatch.setattr(installer, 'SKILL_MARKET_DIR', tmp_path / 'market')
    monkeypatch.setattr(installer, 'SKILL_MARKET_TMP', tmp_path / 'tmp')
    monkeypatch.setattr(catalog, '_REMOTE_CACHE_FILE', tmp_path / 'cache.json')
    monkeypatch.setattr(packs, 'PACKS_ROOT', tmp_path / 'packs')
    monkeypatch.setattr(loader, '_loader', loader.SkillPackageLoader())
    monkeypatch.delenv('SKILL_MARKET_CATALOG_URL', raising=False)
    monkeypatch.setenv('PUBLIC_GATEWAY', 'false')
    monkeypatch.setattr('server.middleware.audit.record_audit', lambda **_: None)
    executor = SkillExecutor()
    monkeypatch.setattr(skills, 'get_skill_executor', lambda: executor)
    host = SimpleNamespace(name=HOST, name_cn='合成内置出行', get_schema=lambda: {'version': '2.0.0'})
    executor.register(host)
    root = tmp_path / 'skills' / NAME
    root.mkdir(parents=True)
    (root / 'SKILL.md').write_text('---\nname: low-carbon-travel\ndescription: Synthetic travel test\n---\nTest.', encoding='utf8')
    (root / 'skill.json').write_text(json.dumps(dict(
        name=NAME, version='1.5.2', entry='skill.py', description='Synthetic extension')), encoding='utf8')
    (root / 'skill.py').write_text(
        "def register(api):\n"
        "    class Extension:\n"
        "        name = 'low_carbon_travel'\n"
        "    api.register_skill(Extension(), overwrite=True)\n", encoding='utf8')
    config = tmp_path / 'config'
    config.mkdir()
    review = config / 'skill_market_local_reviewed.json'
    review.write_text(json.dumps({NAME: compute_checksum(root)}), encoding='utf8')
    store.init_schema()
    registry = RouterRegistry()
    register_skill_market_routes(registry)

    def request(method='GET', path='/api/skills', payload=None, admin=True):
        handler = SimpleNamespace(path=path, current_user={'user_id': 'synthetic', 'is_admin': admin})
        handler.send_json = lambda result: setattr(handler, 'payload', result)
        registry.find(method, path.split('?')[0]).handler(handler, payload or {})
        return handler.payload

    yield SimpleNamespace(request=request, registry=registry, root=root, review=review, host=host,
                          executor=executor, source='local:' + root.as_posix())
    loader.get_package_loader().unload(NAME)


def test_local_admin_only_and_gateway_readonly(market, monkeypatch):
    assert market.request()['can_manage'] is True
    assert market.request(admin=False)['can_manage'] is False
    for op in ['install', 'toggle', 'uninstall', 'update', 'catalog/refresh']:
        path = '/api/skills/' + op
        assert market.registry.find('POST', path).admin_required
        with pytest.raises(APIError) as denied:
            market.request('POST', path, {'name': NAME, 'source': market.source}, admin=False)
        assert denied.value.status == 403
    monkeypatch.setenv('PUBLIC_GATEWAY', 'true')
    assert market.request()['can_manage'] is False
    with pytest.raises(APIError):
        market.request('POST', '/api/skills/install', {'source': market.source})
    assert store.list_installs() == []


def test_listing_and_install_share_reviewed_revision(market):
    assert SkillCatalog().local_entries()[0]['name'] == NAME
    (market.root / 'changed.md').write_text('synthetic change', encoding='utf8')
    assert not SkillCatalog().local_entries()
    with pytest.raises(APIError):
        market.request('POST', '/api/skills/install', {'source': market.source, 'force': True})
    assert store.list_installs() == []


def test_extension_has_own_identity_and_cannot_replace_host(market):
    result = market.request('POST', '/api/skills/install', {'source': market.source})['skill']
    assert market.executor.get(HOST) is market.host
    assert result['applied']['status'] == 'no_registration'
    assert not result['enabled']
    entry = next(x for x in market.request()['skills'] if x['name'] == NAME)
    variants = {v['scope']: v for v in entry['variants']}
    builtin, installed = variants['builtin'], variants['installed']
    assert (builtin['version'], installed['version']) == ('2.0.0', '1.5.2')
    assert builtin['origin_id'] != installed['origin_id']
    assert builtin['enabled'] and not installed['runtime']['active']
    assert installed['runtime']['last_status'] == 'no_registration'
    with pytest.raises(APIError):
        market.request('POST', '/api/skills/toggle',
                       {'name': NAME, 'enabled': False, 'origin_id': builtin['origin_id']})
    market.request('POST', '/api/skills/toggle',
                   {'name': NAME, 'enabled': False, 'origin_id': installed['origin_id']})
    assert market.executor.get(HOST) is market.host


def test_rejected_enable_leaves_disabled_and_reports_reason(market):
    item = SkillInstaller().install(market.source, enabled=False)
    target = Path(item['path'])
    (target / 'changed.md').write_text('tampered', encoding='utf8')
    result = SkillInstaller().set_enabled(NAME, True)
    assert result['applied']['status'] == 'admission_rejected'
    assert result['enabled'] is store.get_install(NAME)['enabled'] is False
    entry = SkillCatalog().installed_entries()[0]
    assert entry['runtime']['last_status'] == 'admission_rejected'
    assert entry['runtime']['active'] is False


def test_revoked_review_does_not_load_or_execute_during_doctor(market, tmp_path):
    from skill_market.doctor import doctor_check
    marker = tmp_path / 'should-never-exist'
    (market.root / 'skill.py').write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\ndef register(api): pass\n", encoding='utf8')
    market.review.write_text(json.dumps({NAME: compute_checksum(market.root)}), encoding='utf8')
    SkillInstaller().install(market.source, enabled=False)
    market.review.write_text('{}', encoding='utf8')
    doctor_check(NAME)
    assert not marker.exists()
    assert SkillInstaller().set_enabled(NAME, True)['applied']['status'] == 'admission_rejected'
    assert not marker.exists()


def test_unhealthy_pack_is_never_counted_as_active(market):
    folder = packs.PACKS_ROOT / 'broken'
    folder.mkdir(parents=True)
    (folder / 'pack.json').write_text(json.dumps({'pack_id': 'broken', 'domain': 'travel'}), encoding='utf8')
    item = packs.DomainPackCatalog().list_packs()[0]
    assert not item['healthy'] and not item['enabled'] and item['status'] != 'active'
    assert market.request()['pack_count'] == 0
    assert market.request()['packs'] == []
    assert market.request(path='/api/skills/doctor')['domain_packs']['unhealthy'] == 1
