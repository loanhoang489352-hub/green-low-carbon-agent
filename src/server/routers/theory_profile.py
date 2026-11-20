"""Token-owned profile evidence review; all updates use canonical profile transactions."""
import sqlite3
from urllib.parse import urlsplit,parse_qs
from server.errors import APIError
from user_profile.theory_profile import projection,review,TheoryConflict,BEHAVIORS,VALUES,VERSION,_valid_ledger


def register_theory_profile_routes(registry):
    def owned(handler):
        owner=(getattr(handler,'current_user',None) or {}).get('user_id')
        if not owner:raise APIError('UNAUTHORIZED','请先登录查看自己的行为画像。')
        return str(owner),handler.agent.profile_manager

    def send(handler,operation):
        try:handler.send_json({'ok':True,**operation()})
        except TheoryConflict:raise APIError('CONFLICT','画像已更新，请刷新后再处理这条证据。') from None
        except (ValueError,TypeError,KeyError):raise APIError('BAD_REQUEST','证据、目标、版本或更正值无效。') from None
        except (OSError,sqlite3.Error):raise APIError('INTERNAL','行为画像暂不可用，请稍后重试。',status=503) from None

    def get(handler):
        uid,manager=owned(handler)
        selected=parse_qs(urlsplit(handler.path).query).get('behavior_key',[None])[0]
        def operation():
            if selected is not None and selected not in BEHAVIORS:raise ValueError('Invalid target')
            view=projection(manager.get_profile(uid,refresh=True),selected)
            if view.get('status')=='unavailable':raise sqlite3.OperationalError('evidence unavailable')
            return {**view,
                    'labels':BEHAVIORS,'choices':{k:sorted(v) for k,v in VALUES.items()}}
        send(handler,operation)

    def update(handler,data):
        uid,manager=owned(handler)
        def operation():
            if not isinstance(data,dict) or set(data)-{'event_id','action','revision','value','behavior_key','consent'}:
                raise ValueError('Invalid action fields')
            receipt={}
            def mutate(profile):
                if data.get('action')=='clear_target':
                    target=data.get('behavior_key');ledger=profile.get('theory_profile',{})
                    if not _valid_ledger(ledger):raise ValueError('Invalid theory evidence')
                    if target not in BEHAVIORS or data.get('consent') is not True:raise ValueError('Explicit target deletion required')
                    if type(data.get('revision')) is not int or data['revision']!=ledger.get('revision',0):raise TheoryConflict()
                    ledger['events']=[e for e in ledger.get('events',[]) if e.get('behavior_key')!=target]
                    ledger['revision']=ledger.get('revision',0)+1;ledger['schema_version']=VERSION
                    profile['theory_profile']=ledger;result=profile
                else:
                    if not isinstance(data.get('event_id'),str) or len(data['event_id'])!=64:raise ValueError('Stable evidence id required')
                    result=review(profile,data['event_id'],data.get('action'),data.get('revision'),data.get('value'),data.get('behavior_key'))
                receipt.update(revision=result['theory_profile']['revision'],saved=True)
                return result
            if not manager.mutate_profile(uid,mutate):raise sqlite3.OperationalError('profile commit unavailable')
            return {**projection(manager.get_profile(uid,refresh=True)), 'receipt':receipt,
                    'labels':BEHAVIORS,'choices':{k:sorted(v) for k,v in VALUES.items()}}
        send(handler,operation)

    registry.add_route('GET','/api/profile/theory',get,auth_required=True,description='本人目标级理论画像与证据')
    registry.add_route('POST','/api/profile/theory/review',update,auth_required=True,description='本人画像确认、更正、撤回；B2')
