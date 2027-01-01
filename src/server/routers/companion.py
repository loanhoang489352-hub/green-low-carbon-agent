"""MiniMax reference-photo character generation; private transient jobs only."""
import base64
from collections import deque
from io import BytesIO
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageFilter, UnidentifiedImageError
import requests
from server.errors import APIError

PROMPT = ('以图1的人物为唯一身份参考，生成一位完整全身的高品质绿色生活助手角色。'
          '保留可辨认的发型轮廓、五官、眼镜及个人气质；精致三维动画角色质感，生动友善的自然站姿，'
          '绿色服饰与少量嫩芽点缀，精细面部、手部与鞋子。人物从头顶到脚底占画面高度约85%，'
          '正面居中，四肢完整，清晰锐利。背景为均匀的浅灰白单色，四角干净，无阴影、地板、道具、'
          '边框、照片拼贴、其他人物、文字或水印。')
_jobs = {}
_guard = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='companion-image')


def _picture(value):
    if not isinstance(value, str) or not value.startswith(('data:image/png;base64,', 'data:image/jpeg;base64,', 'data:image/webp;base64,')) or len(value) > 1500000:
        raise APIError('BAD_REQUEST', '请上传有效参考照片')
    try:
        raw = base64.b64decode(value.split(',', 1)[1], validate=True)
        with Image.open(BytesIO(raw)) as image:
            if image.width * image.height > 16000000 or min(image.size) < 32:
                raise ValueError('dimensions')
            image.load()
            image = image.convert('RGB')
            image.thumbnail((1024, 1024))
            # The provider requires both edges >=128.
            if min(image.size) < 128 or max(image.size)/min(image.size) > 4:
                raise ValueError('dimensions')
            result = BytesIO(); image.save(result, format='JPEG', quality=94)
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise APIError('BAD_REQUEST', '参考照片需可读取，短边至少128像素、长宽比不超过4:1') from None
    return 'data:image/jpeg;base64,' + base64.b64encode(result.getvalue()).decode('ascii')


def _encode_webp(image, limit=500000, maximum=(768, 1024)):
    image=image.copy()
    image.thumbnail(maximum, Image.Resampling.LANCZOS)
    for quality in (94, 89, 83):
        output=BytesIO()
        image.save(output, format='WEBP', quality=quality, method=5)
        if len(output.getvalue())<=limit:
            return 'data:image/webp;base64,'+base64.b64encode(output.getvalue()).decode('ascii')
    raise ValueError('角色图片过大，无法保存在当前浏览器。')


def _light_background_mask(image):
    """Remove only a light, neutral background connected to the canvas edge."""
    sample=image.convert('RGB')
    sample.thumbnail((512,512), Image.Resampling.LANCZOS)
    pixels=np.asarray(sample, dtype=np.int16)
    height,width=pixels.shape[:2]
    patch=max(4,min(width,height)//32)
    corners=[pixels[:patch,:patch],pixels[:patch,-patch:],pixels[-patch:,:patch],pixels[-patch:,-patch:]]
    colors=np.array([np.median(c.reshape(-1,3),axis=0) for c in corners])
    neutral=(np.min(colors,axis=1)>=212)&((np.max(colors,axis=1)-np.min(colors,axis=1))<=32)
    if np.count_nonzero(neutral)<3:
        return None
    background=np.median(colors[neutral],axis=0)
    if np.max(np.abs(colors[neutral]-background))>35:
        return None
    candidate=(np.min(pixels,axis=2)>=195)&((np.max(pixels,axis=2)-np.min(pixels,axis=2))<=38)&(np.max(np.abs(pixels-background),axis=2)<=58)
    flat=candidate.ravel()
    seen=np.zeros(flat.size,dtype=bool)
    frontier=deque()
    for y in range(height):
        for x in (0,width-1):
            pos=y*width+x
            if flat[pos] and not seen[pos]:seen[pos]=True;frontier.append(pos)
    for x in range(width):
        for y in (0,height-1):
            pos=y*width+x
            if flat[pos] and not seen[pos]:seen[pos]=True;frontier.append(pos)
    while frontier:
        pos=frontier.popleft(); y,x=divmod(pos,width)
        for neighbor in ((pos-1 if x else -1),(pos+1 if x<width-1 else -1),
                         (pos-width if y else -1),(pos+width if y<height-1 else -1)):
            if neighbor>=0 and flat[neighbor] and not seen[neighbor]:
                seen[neighbor]=True;frontier.append(neighbor)
    share=float(np.count_nonzero(seen))/flat.size
    if share<.12 or share>.96:
        return None
    mask=Image.fromarray(np.where(seen.reshape(height,width),0,255).astype('uint8'),'L')
    return mask.resize(image.size,Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(.7))


def _prepare_avatar(image):
    if image.width*image.height>16000000 or min(image.size)<128:
        raise ValueError('角色图片尺寸无效。')
    rgba=image.convert('RGBA')
    original_alpha=rgba.getchannel('A')
    alpha=original_alpha if original_alpha.getextrema()[0]<245 else _light_background_mask(rgba)
    if alpha is None:
        return {'image':_encode_webp(rgba.convert('RGB')),'avatar':None,'background_removed':False}
    rgba.putalpha(alpha)
    strong=alpha.point(lambda value:255 if value>=128 else 0)
    bounds=strong.getbbox()
    if bounds is None:
        raise ValueError('角色主体不清晰，请重新生成。')
    left,top,right,bottom=bounds
    subject_w,subject_h=right-left,bottom-top
    if subject_w<image.width*.08 or subject_h<image.height*.18:
        raise ValueError('角色主体太小，请重新生成。')
    padding=max(8,round(subject_h*.055))
    canvas_h=max(subject_h+2*padding,round((subject_w+2*padding)/.75))
    canvas_w=round(canvas_h*.75)
    canvas=Image.new('RGBA',(canvas_w,canvas_h),(0,0,0,0))
    canvas.alpha_composite(rgba.crop(bounds),((canvas_w-subject_w)//2,(canvas_h-subject_h)//2))
    head_side=max(64,round(subject_h*.43))
    center=(left+right)//2
    head=rgba.crop((center-head_side//2,top,center-head_side//2+head_side,top+head_side))
    return {'image':_encode_webp(canvas),'avatar':_encode_webp(head,limit=110000,maximum=(256,256)),
            'background_removed':True}


def _generate(key, photo):
    try:
        response = requests.post('https://api.minimax.cn/v1/images/edits',
            headers={'Authorization': 'Bearer ' + key}, json={
                'model':'MiniMax-H3-Image', 'prompt':PROMPT,
                'images':[{'image_url':photo}], 'size':'1760x2368', 'n':1,
                'response_format':'b64_json', 'output_format':'png'}, timeout=(10, 420))
        if response.status_code in (401,403):
            raise ValueError('MiniMax Key 无权限，请核对订阅和图片模型权限。')
        if response.status_code in (402,429):
            raise ValueError('MiniMax 额度不足或请求限流；没有自动切换付费方式。')
        if response.status_code != 200:
            raise ValueError('MiniMax 图片服务暂未完成生成，请稍后手动重试。')
        result=response.json(); images=result.get('data') or []
        encoded=images[0].get('b64_json') if images and isinstance(images[0],dict) else None
        if not isinstance(encoded,str) or len(encoded)>16000000:
            raise ValueError('图片服务没有返回有效角色图片。')
        raw=base64.b64decode(encoded,validate=True)
        with Image.open(BytesIO(raw)) as image:
            if image.width*image.height>16000000:raise ValueError('dimensions')
            image.load()
            return _prepare_avatar(image)
    except requests.RequestException:
        raise ValueError('图片服务连接中断或超时；可能已消耗额度，请确认后再手动重试。') from None


def _run(job_id, key, photo):
    try:
        value=_generate(key,photo); status, error='done', None
    except Exception as exc:
        value={}; status='failed'
        error=str(exc) if isinstance(exc,ValueError) and len(str(exc))<160 else '角色生成未完成，请检查照片或稍后重试。'
    with _guard:
        if job_id in _jobs:_jobs[job_id].update(status=status,error=error,**value)


def register_companion_routes(registry):
    def owner(handler):
        uid=(getattr(handler,'current_user',None) or {}).get('user_id')
        if not uid:raise APIError('UNAUTHORIZED','请登录后生成专属角色')
        return str(uid)

    def generate(handler,data):
        uid=owner(handler)
        from llm.user_keys import get_provider_key
        key=get_provider_key(uid,'minimax')
        if not key:raise APIError('BAD_REQUEST','请在设置中保存你自己的 MiniMax Key，再生成专属角色。')
        if data.get('consent') is not True:raise APIError('BAD_REQUEST','请确认将照片发送给 MiniMax 生成角色')
        photo=_picture(data.get('image'))
        with _guard:
            now=time.monotonic()
            for ident in list(_jobs):
                if now-_jobs[ident]['created']>600:del _jobs[ident]
            if any(v['owner']==uid and v['status']=='running' for v in _jobs.values()):
                raise APIError('CONFLICT','你的角色正在生成，请等待完成')
            if sum(v['status']=='running' for v in _jobs.values())>=2 or len(_jobs)>=100:
                raise APIError('RATE_LIMITED','图片生成繁忙，请稍后再试')
            ident=secrets.token_hex(16)
            _jobs[ident]={'owner':uid,'created':now,'status':'running'}
        _pool.submit(_run,ident,key,photo)
        handler.send_json({'job_id':ident,'status':'running','provider':'MiniMax'})

    def provider_status(handler):
        from llm.user_keys import get_provider_key
        handler.send_json({'provider':'minimax','configured':bool(get_provider_key(owner(handler),'minimax'))})

    def save_provider(handler,data):
        from llm.user_keys import save_provider_key
        uid=owner(handler)
        key=data.get('api_key')
        if not isinstance(key,str) or not 8<=len(key)<=512 or any(char.isspace() for char in key):
            raise APIError('BAD_REQUEST','请输入有效的 MiniMax API Key（不得包含空格或换行）')
        save_provider_key(uid,key,'minimax','MiniMax-H3-Image')
        handler.send_json({'provider':'minimax','configured':True})

    def prepare_saved(handler,data):
        owner(handler)
        value=data.get('image')
        if not isinstance(value,str) or not value.startswith(('data:image/png;base64,','data:image/jpeg;base64,','data:image/webp;base64,')) or len(value)>700000:
            raise APIError('BAD_REQUEST','请选择已保存的有效形象图片')
        try:
            raw=base64.b64decode(value.split(',',1)[1],validate=True)
            with Image.open(BytesIO(raw)) as image:
                if image.width*image.height>16000000 or min(image.size)<128:
                    raise ValueError('dimensions')
                image.load();prepared=_prepare_avatar(image)
        except (ValueError,OSError,UnidentifiedImageError,Image.DecompressionBombError):
            raise APIError('BAD_REQUEST','这张形象无法可靠处理，请重新生成。') from None
        if not prepared['background_removed']:
            handler.send_json({'background_removed':False})
            return
        handler.send_json(prepared)

    def status(handler,data):
        uid=owner(handler)
        with _guard:
            value=_jobs.get(data.get('job_id')) if isinstance(data.get('job_id'),str) else None
            if not value or value['owner']!=uid or time.monotonic()-value['created']>600:
                raise APIError('NOT_FOUND','生成任务不存在或已过期，请重新生成')
            result={k:v for k,v in value.items() if k in ('status','image','avatar','background_removed','error')}
        handler.send_json(result)
    registry.add_route('POST','/api/companion/generate',generate,auth_required=True,description='生成专属小绿角色')
    registry.add_route('POST','/api/companion/generation',status,auth_required=True,description='查看专属角色生成结果')
    registry.add_route('GET','/api/companion/provider',provider_status,auth_required=True,description='查看本人图片生成配置')
    registry.add_route('POST','/api/companion/provider-key',save_provider,auth_required=True,description='保存本人图片生成 Key')
    registry.add_route('POST','/api/companion/prepare',prepare_saved,auth_required=True,description='本地裁切本人已保存的形象')
