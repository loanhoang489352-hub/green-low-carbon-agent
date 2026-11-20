"""Authenticated, voluntary B1 shadow observations; no inference from chat."""
import sqlite3
from urllib.parse import parse_qs, urlsplit
from server.errors import APIError
from user_profile.behavior_store import BehaviorStore, BehaviorConflict


def register_behavior_routes(registry):
    def owner(handler):
        uid = (getattr(handler, 'current_user', None) or {}).get('user_id')
        if not uid:
            raise APIError('UNAUTHORIZED', '请先登录再查看或提交行为反馈。')
        return str(uid)

    def call(handler, func):
        try:
            handler.send_json({'ok': True, **func()})
        except BehaviorConflict:
            raise APIError('CONFLICT', '反馈编号已用于不同内容，请刷新后重试。') from None
        except (ValueError, TypeError, KeyError):
            raise APIError('BAD_REQUEST', '行为反馈字段、引用或同意状态无效。') from None
        except (OSError, sqlite3.Error):
            raise APIError('INTERNAL', '行为记录暂不可用，请稍后重试。', status=503) from None

    def state(handler):
        uid = owner(handler)
        query = parse_qs(urlsplit(handler.path).query)
        call(handler, lambda: BehaviorStore().state(uid,query.get('behavior_key',[''])[0],query.get('scope',[''])[0]))

    def append(handler,data):
        uid = owner(handler)
        call(handler, lambda: BehaviorStore().append(uid,data))

    registry.add_route('GET','/api/behavior/state',state,auth_required=True,description='本人目标行为旁路状态')
    registry.add_route('POST','/api/behavior/events',append,auth_required=True,description='明确自报的行为证据；B1旁路')
