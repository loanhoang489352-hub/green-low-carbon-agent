"""Browser → production notes routes → isolated SQLite. Synthetic auth and no providers."""
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from urllib.parse import urlsplit
import pytest


def test_saved_plan_is_private_and_restores_without_sending(tmp_path, monkeypatch):
    api = pytest.importorskip("playwright.sync_api")
    from server import app
    from server.router import reset_registry, get_registry
    from server.routers import notes
    from user_notes import NotesStore
    web = Path(__file__).resolve().parents[1] / 'web'
    store = NotesStore(tmp_path/'notes.db')
    monkeypatch.setattr(notes, 'get_notes_store', lambda: store)
    monkeypatch.setattr(app, 'is_auth_enabled', lambda: True)
    reset_registry()
    notes.register_notes_routes(get_registry())

    def auth(headers, data):
        value = headers.get('Authorization')
        return {'user_id':value[7:]} if value in ('Bearer alpha','Bearer beta') else None

    class Handler(app.RoutedRequestHandler):
        _auth_account_mgr = SimpleNamespace(verify_token=auth)

    http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=http.serve_forever, daemon=True).start()
    origin = f'http://127.0.0.1:{http.server_port}'
    sent = []

    def open_editor(browser, uid):
        page = browser.new_page(viewport={'width':390,'height':820})
        page.set_default_timeout(6000)

        def route(r):
            p = urlsplit(r.request.url).path
            if not r.request.url.startswith(origin+'/'):
                return r.abort()
            if p == '/api/notes':
                return r.continue_()
            if p.startswith('/api/'):
                if r.request.method=='POST' and (p.startswith('/api/chat') or p.startswith('/api/runs')):
                    sent.append(p)
                return r.fulfill(json={'/api/auth/check':dict(valid=True,username=uid,user_id=uid),
                    '/api/conversations':{'conversations':[]}, '/api/models':{'models':[]}}.get(p,{}))
            asset = web / (Path(p).name or 'index.html')
            return r.fulfill(path=asset) if asset.is_file() else r.fulfill(status=404)

        page.route('**/*',route)
        page.add_init_script("for(const k of ['session','account','user']) localStorage.setItem('green_agent_'+k+'_id','"+uid+"')")
        page.goto(origin)
        page.wait_for_function("() => isRegistered")
        page.click('#turn-plan')
        page.click('#plan-library > summary')
        return page

    try:
        with api.sync_playwright() as pw:
            browser = pw.chromium.launch()
            first = open_editor(browser,'alpha')
            first.fill('#plan-goal','合成计划')
            first.fill('#plan-steps','第一步\n下一步')
            first.click('#plan-store')
            first.get_by_text('已保存到我的笔记。',exact=True).wait_for()
            first.click('#plan-store')
            first.get_by_text('相同版本已保存，无需重复添加。',exact=True).wait_for()
            assert store.list('alpha')['total']==1
            first.close()
            other = open_editor(browser,'beta')
            other.click('#plan-browse')
            other.get_by_text('还没有保存的计划。',exact=True).wait_for()
            assert '合成计划' not in other.content()
            other.close()
            again = open_editor(browser,'alpha')
            again.click('#plan-browse')
            again.locator('#plan-versions button').click()
            again.click('#plan-restore')
            assert again.input_value('#plan-goal') == '合成计划'
            assert again.input_value('#plan-steps') == '第一步\n下一步'
            assert not sent
            browser.close()
    finally:
        http.shutdown()
        http.server_close()
        reset_registry()
