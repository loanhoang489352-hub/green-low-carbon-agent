from io import BytesIO
import pytest


@pytest.mark.parametrize('asset,ctype',[('behavior.html','text/html'),('behavior.js','application/javascript'),
                                      ('amap-init-worker.js','application/javascript')])
def test_actual_static_registry_serves_exact_behavior_asset(tmp_path,asset,ctype):
    from server.routers.system import register_system_routes
    class Registry:
        def __init__(self):self.routes={}
        def add_route(self,method,path,func,**kw):self.routes[method,path]=(func,kw)
    class Handler:
        project_root=tmp_path
        path='/'+asset+'?v=synthetic'
        wfile=BytesIO()
        headers={}
        def send_response(self,value):self.status=value
        def send_header(self,name,value):self.headers[name]=value
        def end_headers(self):pass
    (tmp_path/'web').mkdir();payload='中文 synthetic'.encode();(tmp_path/'web'/asset).write_bytes(payload)
    registry=Registry();register_system_routes(registry);handler=Handler()
    fn,metadata=registry.routes['GET','/'+asset];assert metadata['auth_required'] is False
    fn(handler)
    assert handler.status==200 and handler.wfile.getvalue()==payload
    assert handler.headers['Content-Type'].startswith(ctype)
    assert ('GET','/../config/behavior_support.json') not in registry.routes
