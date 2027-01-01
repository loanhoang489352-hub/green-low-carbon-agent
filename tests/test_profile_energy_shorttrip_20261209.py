from user_profile.domain_mining import extract_domain_facts
from agent.travel.plan_check import check_plan


def test_current_house_move_area_is_mined():
    facts = extract_domain_facts('我家换了一套120平的房子')
    assert [(fact['field'], fact['value']) for fact in facts if fact['field'] == 'home_size_sqm'] == [('home_size_sqm', 120.0)]


def test_house_move_area_rejects_other_or_hypothetical():
    for message in ('朋友换了一套120平的房子', '如果我家换了一套120平的房子',
                    '我家打算换一套120平的房子', '我家换了一套120到150平的房子'):
        assert not any(fact['field'] == 'home_size_sqm' for fact in extract_domain_facts(message))


def test_short_verified_walk_makes_bike_ineligible_for_default():
    walk = {'type': '步行', 'distance_km': .3, 'score': .5}
    bike = {'type': '骑行', 'distance_km': .32, 'score': .9}
    review = check_plan({'routes': [walk, bike], 'recommended': bike})
    assert review.eligible_indexes == (0,)
    assert 'recommendation_ineligible' in review.problems
    assert check_plan({'routes': [walk, bike], 'recommended': walk}).status == 'complete'
