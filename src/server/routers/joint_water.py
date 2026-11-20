"""Authenticated creation/read APIs for explicit joint-water sub-artifacts."""
from urllib.parse import parse_qs,urlsplit
from server.errors import APIError


def register(registry):
    def handle(handler,data):
        from agent.energy import joint_water_artifacts as service
        from paths import HOUSEHOLDS_DB
        current=getattr(handler,'current_user',None) or {}
        user=current.get('user_id')
        if not user:raise APIError('UNAUTHORIZED','需要登录')
        try:
            if handler.command=='POST':
                result=service.create_artifact(HOUSEHOLDS_DB,user,data)
            else:
                query=parse_qs(urlsplit(handler.path).query)
                key='plan_id' if urlsplit(handler.path).path.endswith('/reference') else 'artifact_id'
                values=query.get(key,[])
                if len(values)!=1:raise service.JointWaterError('BAD_REQUEST')
                result=(service.plan_reference if key=='plan_id' else service.read_artifact)(HOUSEHOLDS_DB,user,values[0])
        except service.JointWaterError as error:
            messages={'BAD_REQUEST':'请核对联合用水估算输入','NOT_FOUND':'记录不存在或不属于当前账号',
                'CONFLICT':'方案已变化或请求编号已使用，请重新核对',
                'DEPENDENCY_DOWN':'联合用水记录暂不可用，请稍后重试'}
            raise APIError(error.code,messages.get(error.code,'联合用水记录暂不可用')) from None
        handler.send_json({'ok':True,**result})
    registry.add_route('GET','/api/energy/joint-water/reference',handle,auth_required=True)
    registry.add_route('POST','/api/energy/joint-water',handle,auth_required=True)
    registry.add_route('GET','/api/energy/joint-water',handle,auth_required=True)
