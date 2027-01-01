import base64
from io import BytesIO
import time
from types import SimpleNamespace
import pytest
from PIL import Image
from PIL import ImageDraw
from server.routers import companion as c
from server.errors import APIError


def picture():
    out=BytesIO();Image.new('RGB',(256,256),'green').save(out,format='PNG')
    return base64.b64encode(out.getvalue()).decode()


def character_picture(background='#f3f3f3'):
    image=Image.new('RGB',(960,1280),background)
    drawing=ImageDraw.Draw(image)
    drawing.ellipse((300,100,660,470),fill='#efc5a9')
    drawing.ellipse((300,100,660,230),fill='#283027')
    drawing.rectangle((340,430,620,1040),fill='#24754b')
    drawing.rectangle((390,1030,455,1190),fill='#274f38')
    drawing.rectangle((505,1030,570,1190),fill='#274f38')
    drawing.ellipse((416,285,445,310),fill='white')
    drawing.ellipse((515,285,544,310),fill='white')
    out=BytesIO();image.save(out,format='PNG')
    return base64.b64encode(out.getvalue()).decode()


def test_provider_receives_photo_and_returns_character(monkeypatch):
    calls=[]
    def post(url,**kwargs):
        calls.append((url,kwargs));return SimpleNamespace(status_code=200,json=lambda:{'data':[{'b64_json':character_picture()}]})
    monkeypatch.setattr(c.requests,'post',post)
    result=c._generate('synthetic-key',c._picture('data:image/png;base64,'+picture()))
    assert result['image'].startswith('data:image/webp;base64,')
    assert result['avatar'].startswith('data:image/webp;base64,')
    assert result['background_removed'] is True
    with Image.open(BytesIO(base64.b64decode(result['image'].split(',',1)[1]))) as prepared:
        assert prepared.mode=='RGBA'
        assert prepared.getpixel((0,0))[3]<10
        assert prepared.getpixel((prepared.width//2,prepared.height//2))[3]>240
        assert .70<prepared.width/prepared.height<.80
        assert prepared.height>=800
    assert calls[0][0].endswith('/images/edits')
    payload=calls[0][1]['json']
    assert payload['images'][0]['image_url'].startswith('data:image/jpeg;')
    assert payload['model']=='MiniMax-H3-Image' and payload['n']==1
    assert payload['size']=='1760x2368'


def test_cutout_preserves_enclosed_white_detail_and_rejects_complex_background():
    raw=base64.b64decode(character_picture())
    with Image.open(BytesIO(raw)) as image:
        prepared=c._prepare_avatar(image)
    with Image.open(BytesIO(base64.b64decode(prepared['image'].split(',',1)[1]))) as output:
        assert output.getpixel((0,0))[3]<10
        assert any(output.getpixel((x,y))[3]>200 and min(output.getpixel((x,y))[:3])>205
                   for y in range(output.height//5,output.height//2) for x in range(output.width//3,output.width*2//3))
    with Image.open(BytesIO(base64.b64decode(character_picture('#8265a1')))) as image:
        assert c._prepare_avatar(image)['background_removed'] is False


def test_prepare_saved_image_uses_local_processing_only(monkeypatch):
    routes={}
    class Registry:
        def add_route(self,method,path,handler,**kwargs):
            assert kwargs['auth_required'];routes[path]=handler
    class Handler:
        current_user={'user_id':'synthetic-owner'}
        def send_json(self,value):self.sent=value
    c.register_companion_routes(Registry())
    monkeypatch.setattr(c.requests,'post',lambda *args,**kwargs:pytest.fail('provider must not be called'))
    handler=Handler()
    routes['/api/companion/prepare'](handler,{'image':'data:image/png;base64,'+character_picture()})
    assert handler.sent['background_removed'] is True
    assert handler.sent['image'].startswith('data:image/webp;base64,')
    assert handler.sent['avatar'].startswith('data:image/webp;base64,')
    compressed=BytesIO();Image.new('RGB',(5000,4000),'white').save(compressed,format='PNG')
    with pytest.raises(APIError):
        routes['/api/companion/prepare'](handler,{'image':'data:image/png;base64,'+base64.b64encode(compressed.getvalue()).decode()})


@pytest.mark.parametrize('status',[401,402,429,500])
def test_provider_errors_no_retry(monkeypatch,status):
    calls=[]
    monkeypatch.setattr(c.requests,'post',lambda *a,**kw:calls.append(1) or SimpleNamespace(status_code=status))
    with pytest.raises(ValueError):c._generate('synthetic','photo')
    assert len(calls)==1


def test_invalid_picture_rejected():
    with pytest.raises(APIError):c._picture('data:image/png;base64,invalid')


def test_routes_bind_owner_and_consent(monkeypatch):
    routes={}
    class Registry:
        def add_route(self,method,path,handler,**kw):
            assert kw['auth_required'];routes[path]=handler
    class Handler:
        current_user={'user_id':'synthetic-a'}
        def send_json(self,value):self.sent=value
    c.register_companion_routes(Registry());h=Handler()
    from llm import user_keys
    monkeypatch.setattr(user_keys,'get_provider_key',lambda uid,p:'synthetic' if uid=='synthetic-a' else None)
    monkeypatch.setattr(c._pool,'submit',lambda *a:None)
    c._jobs.clear()
    with pytest.raises(APIError):routes['/api/companion/generate'](h,{'image':'x'})
    routes['/api/companion/generate'](h,{'consent':True,'image':'data:image/png;base64,'+picture(),'user_id':'victim'})
    ident=h.sent['job_id'];assert c._jobs[ident]['owner']=='synthetic-a'
    with pytest.raises(APIError):routes['/api/companion/generate'](h,{'consent':True,'image':'data:image/png;base64,'+picture()})
    h.current_user={'user_id':'synthetic-b'}
    with pytest.raises(APIError):routes['/api/companion/generation'](h,{'job_id':ident})
    h.current_user={}
    with pytest.raises(APIError):routes['/api/companion/generation'](h,{'job_id':ident})
    c._jobs.clear()


def test_saved_minimax_key_read_does_not_switch_chat(monkeypatch,tmp_path):
    from llm import user_keys as keys
    monkeypatch.setattr(keys,'ACCOUNTS_DB',tmp_path/'accounts.db')
    monkeypatch.setenv('LLM_KEY_MASTER_SECRET','synthetic-image-test-secret')
    monkeypatch.setattr(keys,'_fernet',None)
    keys.save_key('alice','minimax-synthetic','minimax','MiniMax-M3')
    keys.save_key('alice','other-synthetic','deepseek','deepseek-chat')
    assert keys.get_provider_key('alice','minimax')=='minimax-synthetic'
    assert keys.get_key('alice')[1]=='deepseek'
    assert keys.get_provider_key('bob','minimax') is None


def test_companion_key_configuration_is_owned_and_keeps_chat_model(monkeypatch,tmp_path):
    from llm import user_keys as keys
    monkeypatch.setattr(keys,'ACCOUNTS_DB',tmp_path/'accounts.db')
    monkeypatch.setenv('LLM_KEY_MASTER_SECRET','synthetic-image-config-secret')
    keys.reset_fernet()
    keys.save_key('alice','deepseek-synthetic','deepseek','deepseek-chat')
    routes={}
    class Registry:
        def add_route(self,method,path,handler,**kw):
            assert kw['auth_required']
            routes[path]=handler
    class Handler:
        current_user={'user_id':'alice'}
        def send_json(self,value):self.sent=value
    c.register_companion_routes(Registry())
    handler=Handler()
    routes['/api/companion/provider'](handler)
    assert handler.sent=={'provider':'minimax','configured':False}
    with pytest.raises(APIError):
        routes['/api/companion/provider-key'](handler,{'api_key':'bad key'})
    routes['/api/companion/provider-key'](handler,{'api_key':'minimax-synthetic'})
    assert handler.sent=={'provider':'minimax','configured':True}
    assert keys.get_key('alice')[1:] == ('deepseek','deepseek-chat')
    assert keys.get_provider_key('alice','minimax')=='minimax-synthetic'
    handler.current_user={'user_id':'bob'}
    routes['/api/companion/provider'](handler)
    assert handler.sent=={'provider':'minimax','configured':False}
    assert keys.get_provider_key('bob','minimax') is None
