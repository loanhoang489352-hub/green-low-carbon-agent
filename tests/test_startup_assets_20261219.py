import gzip
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from server.startup_assets import serve_index


def get(index, accept='', etag=''):
    headers, status = {}, []
    handler = SimpleNamespace(
        headers={'Accept-Encoding': accept, 'If-None-Match': etag},
        send_response=status.append, send_header=headers.__setitem__,
        end_headers=lambda: None, wfile=BytesIO())
    serve_index(handler, index)
    return status[0], headers, handler.wfile.getvalue()


def test_real_app_gzip_and_revalidation():
    index = Path(__file__).resolve().parents[1] / 'web/index.html'
    code, headers, data = get(index, 'br, gzip')
    assert code == 200 and headers['Content-Encoding'] == 'gzip'
    assert int(headers['Content-Length']) == len(data)
    assert headers['Vary'] == 'Accept-Encoding'
    plain = gzip.decompress(data)
    assert plain.count(b'<script data-asset=') == 18
    assert plain.count(b'<style data-asset=') == 9
    assert plain.count(b'fetchpriority="low"') >= 2
    assert plain.count(b'</script>') == 20
    assert plain.count(b'data-asset="/turn-guide.css?') == 1
    assert plain.index(b'id="turn-review"') < plain.index(b'data-asset="/turn-guide.js?')
    assert plain.index(b'id="message-input"') < plain.index(b'data-asset="/memory-continuity.js')
    code, head, identity = get(index, 'br, gzip;q=0')
    assert code == 200 and 'Content-Encoding' not in head and identity == plain
    assert int(head['Content-Length']) == len(identity)
    code, head, cached = get(index, 'gzip', headers['ETag'])
    assert code == 304 and cached == b'' and head['ETag'] == headers['ETag']


def test_inline_cannot_terminate_tag_or_read_arbitrary_paths(tmp_path):
    index = tmp_path / 'index.html'
    index.write_text('<script src="/a.js?v=1"></script>\n<script src="/../secret.js?v=2"></script>')
    module = tmp_path / 'a.js'
    module.write_text('/* </ScRiPt> */')
    _, headers, page = get(index)
    assert page.lower().count(b'</script>') == 2
    assert b'src="/../secret.js' in page
    import os
    previous = module.stat().st_mtime
    module.write_text('/* changed */')
    os.utime(module, (previous, previous+5))
    code, _, data = get(index, etag=headers['ETag'])
    assert code == 200 and b'changed' in data
