"""The real server must serve the stylesheet linked by the public page."""
from io import BytesIO
from pathlib import Path
from server.router import RouterRegistry
from server.routers.system import register_system_routes
import pytest

@pytest.mark.parametrize('path,mime,marker', [
    ('/turn-guide.js', 'application/javascript', b'TurnGuide'),
    ('/turn-guide.css', 'text/css', b'#turn-review'),
    ('/chat-experience.css', 'text/css', b'.answer-body'),
    ('/visual-system.css', 'text/css', b'.market-hero'),
    ('/codex-ui.css', 'text/css', b'.codex-code-block'),
    ('/codex-stream.js', 'application/javascript', b'CodexStream'),
    ('/energy-report.js', 'application/javascript', b'EnergyReport'),
    ('/chat-notes.js', 'application/javascript', b'openChatNotes'),
    ('/chat-commands.js', 'application/javascript', b'ChatCommands'),
    ('/profile-wiki.js', 'application/javascript', b'openProfileWiki'),
    ('/profile-wiki.css', 'text/css', b'.wiki-panel'),
])
def test_experience_assets_are_public_served(path, mime, marker):
    registry = RouterRegistry()
    register_system_routes(registry)
    route = registry.find('GET', path)
    assert route and not route.auth_required
    class Handler:
        path = '/'
        project_root = Path(__file__).parents[1]
        wfile = BytesIO()
        headers = {}
        def send_response(self, code): self.code = code
        def send_header(self, name, value): self.headers[name] = value
        def end_headers(self): pass
    handler = Handler()
    handler.path = path + '?v=20261014'
    route.handler(handler)
    assert handler.code == 200
    assert handler.headers['Content-Type'].startswith(mime)
    assert marker in handler.wfile.getvalue()
