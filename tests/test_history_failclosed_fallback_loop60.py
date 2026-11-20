import pytest
from server.errors import APIError
from server.router import RouterRegistry
from server.routers.chat import register_chat_routes
from server.routers.profile import register_profile_routes


@pytest.mark.parametrize('method,path,data',[
    ('GET','/api/conversations',None),('GET','/api/conversation/owned',None),
    ('POST','/api/conversation/history',{'conversation_id':'owned'})])
def test_fallback_refuses_history_without_accessing_agent(method,path,data):
    registry=RouterRegistry();register_chat_routes(registry);register_profile_routes(registry)
    class Handler:
        current_user={'user_id':'synthetic-owner'}
        @property
        def agent(self):raise AssertionError('fallback must not access agent')
    handler=Handler();handler.path=path
    fn=registry.find(method,path).handler
    with pytest.raises(APIError) as error:
        fn(handler) if data is None else fn(handler,data)
    assert error.value.status==503
