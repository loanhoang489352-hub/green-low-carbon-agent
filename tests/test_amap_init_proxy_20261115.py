from contextlib import contextmanager
from io import BytesIO
import json
import urllib.parse
import pytest
from server.routers import maps


class Handler:
    path='/api/map/sdk-init?key=attacker&url=http://invalid.test/'
    headers={'Cookie':'PRIVATE_COOKIE','Authorization':'PRIVATE_AUTH'}
    def __init__(self):self.wfile=BytesIO();self.sent_headers={}
    def send_response(self,status):self.status=status
    def send_header(self,k,v):self.sent_headers[k]=v
    def end_headers(self):pass
    def send_json(self,data,status=200):self.status=status;self.data=data


@pytest.fixture
def upstream(monkeypatch):
    monkeypatch.setattr(maps,'_js_credentials',lambda:('configured-public-js-key','server-security-not-forwarded'))
    class Opener:
        body=b'{"icon":"i","tile":"t","style":"s"}'
        calls=[]
        @contextmanager
        def open(self,request,timeout):
            self.calls.append((request,timeout));yield BytesIO(self.body)
    opener=Opener();monkeypatch.setattr(maps.urllib.request,'build_opener',lambda *args:opener)
    return opener


def test_exact_upstream_and_configured_key_no_client_credentials(upstream):
    handler=Handler();maps.sdk_init_proxy(handler)
    req,timeout=upstream.calls[0];url=urllib.parse.urlsplit(req.full_url)
    assert url.scheme=='https' and url.hostname=='jsapi.amap.com' and url.path=='/web/init'
    assert urllib.parse.parse_qs(url.query)=={'key':['configured-public-js-key']}
    assert not any(k.lower() in ('cookie','authorization') for k in req.headers)
    assert timeout==8 and handler.status==200
    assert json.loads(handler.wfile.getvalue())=={'icon':'i','tile':'t','style':'s'}


@pytest.mark.parametrize('body',[b'not JSON',b'[]',b'{"icon":"i"}',b'x'*65537],
                         ids=['non-json','array','missing-fields','over64KiB'])
def test_invalid_or_oversized_metadata_fails_closed(upstream,body):
    upstream.body=body;handler=Handler();maps.sdk_init_proxy(handler)
    assert handler.status==502 and not handler.wfile.getvalue()


def test_missing_config_does_not_call_provider(monkeypatch):
    monkeypatch.setattr(maps,'_js_credentials',lambda:('',''));handler=Handler();maps.sdk_init_proxy(handler)
    assert handler.status==503
