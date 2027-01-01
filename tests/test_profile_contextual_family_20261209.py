"""Synthetic regression for a household count answer bound to one prior question."""
import pytest

from user_profile.conversation_facts import parse_explicit_profile_updates


HOUSEHOLD_QUESTION = '目前记录为6人，请告诉我实际有几口人。'


@pytest.mark.parametrize('answer', ['实际五个人', '现在是5人', '5', '五口人'])
def test_owned_household_question_allows_short_explicit_count(answer):
    parsed = parse_explicit_profile_updates(answer, previous_assistant_message=HOUSEHOLD_QUESTION)
    assert parsed['home_energy_usage']['family_size'] == 5
    assert parsed['basic_info']['family_type'] == '5+'


@pytest.mark.parametrize('question,answer', [
    ('', '实际五个人'),
    ('家庭人数需要调整吗？', '五'),
    ('你家几口人，月电费多少？', '五'),
    ('这次旅行实际有几个人同行？', '实际五个人'),
    ('目前记录为6人，请告诉我实际有几口人。', '朋友家实际五个人'),
    ('目前记录为6人，请告诉我实际有几口人。', '如果是五个人'),
    ('目前记录为6人，请告诉我实际有几口人。', '实际五个人吗？'),
    ('目前记录为6人，请告诉我实际有几口人。', '以前是五个人'),
    ('目前记录为6人，请告诉我实际有几口人。', '实际五个人或六个人'),
    ('目前记录为6人，请告诉我实际有几口人。', '不是五个人'),
    ('目前记录为6人，请告诉我实际有几口人。' + '其他报告内容。' * 100, '五'),
])
def test_unbound_or_unsafe_short_answer_never_updates_family(question, answer):
    parsed = parse_explicit_profile_updates(answer, previous_assistant_message=question)
    assert 'family_size' not in parsed['home_energy_usage']


def test_direct_self_report_still_works_without_prior_question():
    parsed = parse_explicit_profile_updates('我家5人')
    assert parsed['home_energy_usage']['family_size'] == 5


def test_skill_persists_context_bound_family_fact_in_isolated_profile(tmp_path):
    from agent.skills.profile_mining_skill import ProfileMiningSkill
    from agent.skills.skill import SkillContext
    from user_profile.user_profile import UserProfileManager

    manager = UserProfileManager(tmp_path / 'profile.db')
    result = ProfileMiningSkill().execute(SkillContext(
        user_id='synthetic', message='实际五个人', metadata={
            'profile_manager': manager,
            'previous_assistant_message': HOUSEHOLD_QUESTION,
        }))
    assert result.success
    assert 'family_size' in result.data['updated_fields']
    assert manager.get_profile('synthetic', refresh=True)['behavior_profile']['home_energy_usage']['family_size'] == 5
