from copy import deepcopy
from types import SimpleNamespace

from user_profile.inferred_updates import apply_inferred_learning


class ProfileManager:
    def __init__(self, profile):
        self.profile = deepcopy(profile)

    def get_profile(self, user_id, refresh=False):
        return deepcopy(self.profile)

    def update_profile(self, user_id, changes):
        self.profile.update(deepcopy(changes))
        return True

    def mutate_profile(self, user_id, callback):
        current = deepcopy(self.profile)
        changed = callback(current)
        if changed is not False:
            self.profile = deepcopy(changed if isinstance(changed, dict) else current)
        return True


def test_inferred_topics_never_overwrite_confirmed_interests_or_stage():
    manager = ProfileManager({'eco_profile': {'primary_interests': ['energy_saving'], 'behavior_stage': '维持'},
                              'preference_learning': {'confirmed_interests': ['energy_saving'], 'rejected_topics': ['diet_eco']}})
    apply_inferred_learning(manager, 'alice', {'detected_interests': [('low_carbon_travel', .8), ('diet_eco', .9)],
        'behavior_indicators': [{'stage': '意向', 'confidence': .9}]})
    assert manager.profile['eco_profile']['primary_interests'] == ['energy_saving']
    assert manager.profile['eco_profile']['behavior_stage'] == '维持'
    learned = manager.profile['preference_learning']
    assert learned['inferred_interests'] == ['low_carbon_travel']
    assert learned['learning_confidence']['low_carbon_travel']['status'] == 'inferred'
    assert learned['inferred_attributes']['behavior_stage']['status'] == 'inferred'


def test_response_generator_resolves_changed_user_client(monkeypatch):
    import llm
    from agent.response import ResponseGenerator
    clients = iter([SimpleNamespace(model='old'), SimpleNamespace(model='new'), None])
    monkeypatch.setattr(llm, 'get_llm_client', lambda: next(clients))
    generator = ResponseGenerator()
    assert generator._get_llm_client().model == 'old'
    assert generator._get_llm_client().model == 'new'
    assert generator._get_llm_client() is None


def test_prompt_accepts_location_and_keeps_inference_separate():
    from llm.client import build_chat_prompt
    messages = build_chat_prompt('怎么走', user_profile={'preferences': {'response_length': 'short'},
        'preference_learning': {'inferred_interests': ['energy_saving']}},
        current_location={'source': 'profile', 'city': '北京'})
    system = '\n'.join(m['content'] for m in messages if m['role'] == 'system')
    assert '确认事实与推测分开' in system
    assert '不代表实时位置' in system
    assert '用户偏好简短回答' in system


def test_location_response_uses_browser_address_and_does_not_claim_default(monkeypatch):
    from agent.core import GreenAgent
    import utils.geolocate as geo
    agent = GreenAgent.__new__(GreenAgent)
    agent._save_conversation = lambda *args: None
    monkeypatch.setattr(geo, 'normalize_browser_location', lambda data: geo.GeoInfo(source='browser',
        city='上海', detail='浦东新区世纪大道', accuracy_m=28, coordinate_system='gcj02'))
    actual = agent._handle_location_query('alice', '我在哪', 'test', {'source':'browser'})
    assert '浦东新区世纪大道' in actual.message and '28' in actual.message
    monkeypatch.setattr(geo, 'best_location', lambda **kwargs: geo.GeoInfo(source='default', city='北京'))
    fallback = agent._handle_location_query('alice', '我在哪', 'test')
    assert '你现在在' not in fallback.message
    assert '北京' not in fallback.message
    assert '还没有获得' in fallback.message
