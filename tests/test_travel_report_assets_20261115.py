from io import BytesIO
import importlib.util
from pathlib import Path
import json
import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_static_route_serves_shared_skill_renderer_and_not_a_missing_web_copy(tmp_path):
    from server.routers.system import register_system_routes
    class Registry:
        def __init__(self): self.routes = {}
        def add_route(self, method, path, function, **metadata): self.routes[method, path] = function, metadata
    class Handler:
        project_root = tmp_path
        path = '/travel-report.js?v=synthetic'
        wfile = BytesIO()
        headers = {}
        def send_response(self, code): self.status = code
        def send_header(self, key, value): self.headers[key] = value
        def end_headers(self): pass
    asset = tmp_path / 'skills/low-carbon-travel/assets/report.js'
    asset.parent.mkdir(parents=True); asset.write_bytes(b'/* shared renderer */')
    registry = Registry(); register_system_routes(registry)
    function, metadata = registry.routes['GET', '/travel-report.js']
    assert metadata['auth_required'] is False
    handler = Handler(); function(handler)
    assert handler.status == 200 and handler.wfile.getvalue() == asset.read_bytes()
    assert handler.headers['Content-Type'].startswith('application/javascript')
    assert ('GET', '/skills/low-carbon-travel/assets/report.js') not in registry.routes


def test_missing_renderer_fails_as_unavailable_not_empty_success(tmp_path):
    from server.errors import APIError
    from server.routers.system import register_system_routes
    class Registry:
        def add_route(self, method, path, function, **metadata):
            if path == '/travel-report.js': self.function = function
    class Handler:
        project_root = tmp_path
        path = '/travel-report.js'
    registry = Registry(); register_system_routes(registry)
    with pytest.raises(APIError): registry.function(Handler())


@pytest.fixture
def checker():
    spec = importlib.util.spec_from_file_location('travel_report_check', ROOT / 'skills/low-carbon-travel/scripts/check_result.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module.check


@pytest.mark.parametrize('field', ['distance_km', 'duration_min', 'cost_yuan', 'carbon_kg'])
@pytest.mark.parametrize('value', [True, -1, float('nan'), float('inf'), 10**1000])
def test_preflight_checks_actual_route_units_and_invalid_numbers(checker, field, value):
    assert checker({'routes': [{'type': '地铁', field: value}]})


def test_preflight_keeps_zero_unknown_and_partial_itinerary(checker):
    assert checker({'routes': [{'type': '步行', 'distance_km': 0, 'carbon_kg': 0, 'cost_yuan': None}]}) == []
    assert checker({'tool_result': {'request_kind':'itinerary', 'itinerary':{'days':[{'legs':[{'routes':[]}]}]}}}) == []
    assert checker({'request_kind':'itinerary', 'itinerary':{'days':[{'legs':[None]}]}})


def test_page_loads_and_invokes_shared_renderer_for_live_and_history_messages():
    page = (ROOT / 'web/index.html').read_text(encoding='utf-8')
    # The current Studio owns the confirmed report link. Do not double-mount
    # the earlier standalone renderer into a preview or an archived message.
    assert '/theory-showcase.js?v=' in page and '/codex-stream.js?v=' in page
    assert 'window.TheoryShowcase?.mount?.(messageEl,' in page
    assert 'mountAssistantExtras(deliveredMessage,' in page
    assert 'mountAssistantExtras(lastHistMsg,' in page
    assert 'window.TravelReport.mount(' not in page


def test_local_skill_manifest_and_standard_metadata_versions_match():
    import yaml
    package = ROOT / 'skills/low-carbon-travel'
    front = yaml.safe_load((package / 'SKILL.md').read_text(encoding='utf-8').split('---')[1])
    assert front['metadata']['version'] == json.loads((package / 'skill.json').read_text(encoding='utf-8'))['version'] == '1.5.2'
