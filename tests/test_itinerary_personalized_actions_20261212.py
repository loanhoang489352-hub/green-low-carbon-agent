from agent.travel.handler import itinerary_personalized_actions


def test_current_choices_and_confirmed_travel_habit_shape_advice():
    profile = {'behavior_profile': {'travel_habits': {'commute_mode': '地铁',
        '_evidence': {'commute_mode': {'status': 'confirmed', 'source': 'chat_explicit'}}}}}
    result = itinerary_personalized_actions({'mode': 'transit'},
        {'selected_hotel': {'id': 'h1'}}, profile)
    assert len(result) == 3
    assert [item['basis'] for item in result] == ['本次明确选择', '本次住宿选择', '已确认的出行画像']
    assert '地铁' in result[2]['action']


def test_unconfirmed_household_or_travel_guess_is_not_personalized():
    profile = {'behavior_profile': {'travel_habits': {'commute_mode': '地铁',
        '_evidence': {'commute_mode': {'status': 'estimated', 'source': 'model'}}},
        'home_energy_usage': {'family_size': 7}}}
    assert itinerary_personalized_actions({}, {}, profile) == []
