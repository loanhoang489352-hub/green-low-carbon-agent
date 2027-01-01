"""Synthetic regression for replacing one pending stop and resuming a multi-turn trip."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.test_experience_chat_entry_20261028 import chat

from agent.travel import journey
from agent.travel.itinerary import apply_itinerary_change, itinerary_turn
from agent.travel.time_bound import assess_time_bound, render_time_bound
from tests.test_itinerary_journey_20261029 import journey_provider, model
from tests.test_itinerary_time_bound_loop43 import specimen


@pytest.fixture
def pending(journey_provider):
    m = model(choice_first=True, origin='当前位置', user_constraint_text='杭州玩两天',
              proposal={'schema_version': 1, 'assumptions': ['仅供参考'],
                        'compare_by': ['duration', 'carbon'], 'if_single': 'walk',
                        'days': [{'day': day, 'city': '杭州', 'stops': [
                            {'name': name, 'stay_minutes': stay} for name, stay in stops]}
                            for day, stops in enumerate((
                                [('西湖', 90), ('旧点位', 20), ('断桥', 0)],
                                [('灵隐寺', 40), ('河坊街', 65), ('杭州博物馆', 70)]), 1)]})
    j = m['journey'] = journey.build_journey(m, '')
    first = j['days'][0]['places'][0]
    from agent.travel.selection import selected_point
    confirmed = selected_point({'task_id': m['task_id'], 'version': 1, 'status': 'active', 'itinerary': m},
                               {'type': 'travel_place', 'task_id': m['task_id'], 'task_version': 1,
                                'day': 1, 'place_index': 1, 'poi_id': first['id']})
    j['days'][0]['places'][0] = confirmed
    m['confirmed_places'] = {'1': {'1': deepcopy(confirmed)}}
    j['choice_progress'] = {'confirmed': 1, 'remaining': 5, 'total': 6}
    return {'user_id': 'u', 'conversation_id': 'c', 'version': 1,
            'task_id': m['task_id'], 'itinerary': m, 'status': 'active'}


def edit(task, text='第1天第2站改为：雷峰塔'):
    state = {'active_domain': 'travel', 'task_envelopes': {'travel': task}}
    return itinerary_turn(state, text, user_id='u', conversation_id='c')


def test_replacement_preserves_five_unrelated_stays_goals_and_existing_consent(pending):
    old = deepcopy(pending)
    patch = edit(pending).itinerary_change
    m = apply_itinerary_change(pending, patch)['itinerary']
    assert pending == old
    expected = deepcopy(old['itinerary']['proposal'])
    expected['days'][0]['stops'][1] = {'name': '雷峰塔'}
    assert m['proposal'] == expected
    assert m['confirmed_places'] == old['itinerary']['confirmed_places']
    assert m['invalidated_days'] == [1]
    assert 'proposal' not in patch and 'stops' not in patch
    m.update(task_version=2)
    j = journey.build_journey(m, '', previous=m['journey'])
    record = assess_time_bound(dict(pending, version=2), m, j)
    assert [d['stays_known'] for d in record['days']] == [2, 3]
    assert [d['known_suggested_stay_minutes'] for d in record['days']] == [90, 175]
    assert j['choice_stage'] == 'stop'
    assert j['choice_progress']['confirmed'] == 1


@pytest.mark.parametrize('bad', ['version', 'task', 'consent', 'stale_names', 'wrong_slot', 'wrong_user',
                                'duplicate', 'wrong_day_type', 'extra_stops'])
def test_no_replay_or_wholesale_proposal_override(pending, bad):
    patch = edit(pending).itinerary_change
    m = pending['itinerary']
    j = m['journey']
    if bad == 'version':
        j['task_version'] += 1
    elif bad == 'task':
        j['task_id'] = 'another-trip'
    elif bad == 'consent':
        m['confirmed_places']['1']['2'] = deepcopy(m['confirmed_places']['1']['1'])
    elif bad == 'stale_names':
        m['proposal']['days'][0]['stops'][1]['name'] = '另一处'
    elif bad == 'wrong_slot':
        patch['place_index'] = 1
    elif bad == 'wrong_user':
        patch['user_id'] = 'other'
    elif bad == 'wrong_day_type':
        patch['day_index'] = True
    elif bad == 'duplicate':
        patch['name'] = '西湖'
    elif bad == 'extra_stops':
        patch['stops'] = ['越权地点']
    before = deepcopy(pending)
    with pytest.raises(ValueError):
        apply_itinerary_change(pending, patch)
    assert before == pending


def test_time_summary_retains_verified_minima_when_stays_missing(specimen):
    task, m, j = specimen
    for stop in m['proposal']['days'][0]['stops']:
        stop.pop('stay_minutes')
    record = assess_time_bound(task, m, j)
    row = record['days'][0]
    text = render_time_bound(record)
    assert '第1天' in text and '全天时间尚未核实' in text
    assert f"{row['known_route_minimum_minutes']:g}分钟" in text and '1/1' in text
    assert '0/2' in text and '约0分钟' not in text


def test_time_excludes_unrelated_selected_venue_but_keeps_equivalent_label(specimen):
    task, m, j = specimen
    point = j['days'][0]['places'][0]
    point.update(selection_status='user_confirmed', name='雷峰塔')
    row = assess_time_bound(task, m, j)['days'][0]
    assert row['stays_known'] == 1 and row['known_suggested_stay_minutes'] == 650
    assert row['status'] == 'unknown'
    point['name'] = '西湖博物馆景区'
    assert assess_time_bound(task, m, j)['days'][0]['stays_known'] == 2


def test_live_intake_skips_known_duration_and_uses_relative_examples():
    from agent.travel.intake import ask_question
    question = ask_question('trip_date', {'days': 2, 'city': '杭州'}, remaining=3)
    assert '哪天' in question and '明天' in question
    assert '第 2 个问题' not in question and '11月22日' not in question


@pytest.mark.parametrize('habit, expected', [('mixed', '多种方式'), ('地铁', '地铁'), ('unknown-internal', '')])
def test_commute_habit_is_public_friendly_and_does_not_force_a_trip_mode(habit, expected):
    from agent.travel.handler import itinerary_personalized_actions
    profile = {'behavior_profile': {'travel_habits': {'commute_mode': habit, '_evidence': {
        'commute_mode': {'status': 'confirmed', 'source': 'chat_explicit'}}}}}
    actions = itinerary_personalized_actions({'route_preferences': {'mode': 'walking'}}, {}, profile)
    notes = [a['action'] for a in actions if a['basis'] == '已确认的出行画像']
    assert bool(notes) == bool(expected)
    if expected:
        assert expected in notes[0] and '优先对照' not in notes[0]
        assert 'mixed' not in notes[0]


@pytest.mark.parametrize('failure', ['', 'map', 'budget', 'missing_day', 'provider', 'lost_commit',
                                     'model', 'profile', 'plan', 'missing_signal', 'bad_runtime',
                                     'invalid', 'no_progress', 'stale_validation', 'arrival'])
def test_only_an_expected_persisted_choice_is_waiting_user(pending, failure):
    from agent.run_context import mark_waiting_for_user, scoped_agent_run
    j = pending['itinerary']['journey']
    info = {'conversation_commit': {'saved': True}, 'runtime': {'decision': 'ask_user', 'next_input': 'confirm_stop'},
            'domain_execution': {'stop_reason': 'ask_user', 'domain': 'travel',
                                 'validation': {'status': 'waiting_user', 'problems': ['unverified_places']}}}
    if failure == 'map':
        j['days'][0]['unresolved_places'][0]['status'] = 'provider_unavailable'
    if failure == 'budget':
        j['coverage']['budget_limited'] = True
    if failure == 'missing_day':
        j['coverage']['unplanned_days'] = 1
    if failure == 'provider':
        j['days'][0]['unresolved_places'].clear()
    if failure == 'lost_commit':
        info['conversation_commit']['saved'] = False
    if failure == 'model':
        info['model'] = {'success': False}
    if failure in ('profile', 'plan'):
        info[failure + '_commit'] = {'status': 'failed'}
    if failure == 'bad_runtime':
        info['runtime']['next_input'] = 'choose_hotel'
    if failure == 'invalid':
        info['domain_execution']['validation']['problems'].append('invalid_proposal')
    if failure == 'no_progress':
        j['choice_progress']['remaining'] = 0
    if failure == 'stale_validation':
        info['domain_execution']['validation']['status'] = 'partial'
    if failure == 'arrival':
        j['arrival_plan'] = {'status': 'budget_limited', 'routes': []}

    @scoped_agent_run
    def reply(user_id, conversation_id):
        if failure != 'missing_signal':
            mark_waiting_for_user(user_id, conversation_id)
        return SimpleNamespace(tool_result={'itinerary': j}, personalization_info=info)
    result = reply('u', 'c')
    assert result.personalization_info['run']['status'] == ('partial' if failure else 'waiting_user')
    assert j['coverage']['partial'] is True


def test_saved_chat_advances_one_stop_at_a_time_and_replay_is_idempotent(pending, chat, monkeypatch, tmp_path):
    from agent.routing import DialogueStateStore
    from agent.travel.selection import first_pending_stop
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'true')
    agent, provider = chat
    uid = 'synthetic-a'
    provider.places.update({('上海虹桥站', None): ('121.32,31.20', '上海市', '021'),
                            ('杭州', None): ('120.15,30.27', '杭州市', '0571')})
    cid = agent.chat_enhanced(uid, '从上海虹桥站去杭州玩两天', start_new=True).conversation_id
    db = agent._dialogue_store
    state = db.load(uid, cid)
    for k in ('travel_intake', 'dialogue_act', 'expected_slot'):
        state.pop(k, None)
    task = state['task_envelopes']['travel']
    seeded = task['itinerary'] = pending['itinerary']
    seeded.update(origin='上海虹桥站', origin_kind='place', accommodation_request='自行安排')
    seeded['journey'].update(task_id=task['task_id'], task_version=task['version'])
    db.save(uid, cid, state)
    calls = []

    class NoModel:
        def generate_with_llm(self, *args, **kwargs):
            calls.append('generation')
            return ''

    agent.use_llm = True
    agent.response_generator = NoModel()
    text = '第1天第2站改为：雷峰塔'
    key = 'a' * 32
    reply = agent.chat_enhanced(uid, text, cid, command_id=key)
    first = reply
    for n in range(1, 6):
        info = reply.personalization_info
        assert 'itinerary' in (reply.tool_result or {}), (n, reply.message[:200], info.get('understanding'))
        j = reply.tool_result['itinerary']
        assert j['choice_stage'] == 'stop' and j['choice_progress']['confirmed'] == n
        assert j['coverage']['partial'] is True and j['coverage']['legs_verified'] == 0
        assert j['arrival_plan']['status'] == 'verified'
        assert info['run']['status'] == info['command']['status'] == 'waiting_user'
        assert info['runtime']['next_input'] == 'confirm_stop'
        assert info['domain_execution']['validation']['status'] == 'waiting_user'
        assert any(item.get('status') == 'waiting_user' and '核验公共地点' in str(item.get('label'))
                   for item in reply.trace)
        assert '跨城到达与方案比较' not in reply.message and len(reply.message) < 200
        pos = first_pending_stop(j)
        day, index = pos['day'], pos['place_index']
        assert f'第{day}天' in reply.message and f'第{index}站' in reply.message
        row = j['days'][day - 1]
        entry = next(p for p in row['places'] + row['unresolved_places'] if p['place_index'] == index)
        point = (entry.get('candidate_alternatives') or [entry])[0]
        action = dict(type='travel_place', task_id=j['task_id'], task_version=j['task_version'],
                      day=day, place_index=index, poi_id=point['id'])
        reply = agent.chat_enhanced(uid, f"确认第{day}天第{index}站：{point['name']}", cid,
                                    plan_action=action, command_id=str(n) * 32)
        assert point['name'] in reply.message
    assert not calls
    final = reply.tool_result['itinerary']
    assert final['choice_progress']['confirmed'] == 6 and final['coverage']['legs_verified'] == 4
    assert reply.message.index('你确认的行程') < reply.message.index('跨城到达与方案比较')
    assert '旧点位' not in reply.message and '雷峰塔' in reply.message
    assert [d['stays_known'] for d in reply.personalization_info['time_execution']['days']] == [2, 3]
    assert reply.personalization_info['run']['status'] == 'done'
    latest = DialogueStateStore(db.path).load(uid, cid)
    assert latest['task_envelopes']['travel']['itinerary']['journey']['choice_progress']['confirmed'] == 6
    repeated = agent.chat_enhanced(uid, text, cid, command_id=key)
    assert repeated.message == first.message and repeated.personalization_info['run'] == first.personalization_info['run']
    assert DialogueStateStore(db.path).load(uid, cid) == latest
    assert_history_recovery(agent, uid, cid, tmp_path, monkeypatch)
    version = latest['task_envelopes']['travel']['version']
    before_requests = len(provider.requests)
    for question, include, exclude in [
            ('第2天我选了哪些景点？', '杭州博物馆', '雷峰塔'),
            ('我选了哪些景点', '雷峰塔', '旧点位'),
            ('第一天要多久？', '第1天', '第2天'),
            ('这次行程要多久', '日程时间核对', '全天可行')]:
        answer = agent.chat_enhanced(uid, question, cid)
        assert include in answer.message and exclude not in answer.message, (question, answer.message[:160])
        assert answer.personalization_info['run']['status'] == 'done'
        current = db.load(uid, cid)['task_envelopes']['travel']
        assert current['version'] == version and current['itinerary']['confirmed_places'] == latest['task_envelopes']['travel']['itinerary']['confirmed_places']
    for question, include in [('第2天我选了哪些景点？','杭州博物馆'), ('它在哪里','哪一站'), ('第二站','河坊街'),
                              ('那它建议玩多久？', '65 分钟'), ('那天要多久？','第2天'),
                              ('第1天第2站是哪里','雷峰塔'), ('它要玩多久','没有与这个地点匹配'),
                              ('第1天第3站要多久','0 分钟'), ('把它换成雷峰塔','未改动')]:
        answer = agent.chat_enhanced(uid, question, cid)
        assert include in answer.message, (question, answer.message[:150])
        expected_status = 'waiting_user' if include in ('哪一站','未改动') else 'done'
        assert answer.personalization_info['run']['status'] == expected_status
        current = db.load(uid, cid)['task_envelopes']['travel']
        assert current['version'] == version and current['itinerary'] == latest['task_envelopes']['travel']['itinerary']
    for scope, include in [('整个行程', '日程时间核对'), ('第2天', '第2天'), ('第2天第2站', '65 分钟')]:
        agent.chat_enhanced(uid, '我选了哪些景点', cid)
        ambiguous = agent.chat_enhanced(uid, '它要多久', cid)
        assert ambiguous.personalization_info['run']['status'] == 'waiting_user'
        assert '整个行程' in ambiguous.message and '第2天' in ambiguous.message
        resolved = agent.chat_enhanced(uid, scope, cid)
        assert include in resolved.message, (scope, resolved.message)
        assert resolved.personalization_info['run']['status'] == 'done'
    assert not calls and len(provider.requests) == before_requests


def test_archive_keeps_directions_while_choosing_not_the_repeated_arrival_polylines(pending):
    from agent.travel.presentation import presentation_snapshot
    from server.conversation_archive import _presentation
    import json
    j = pending['itinerary']['journey']
    line = '120.10,30.21;120.11,30.22;' * 4500
    route = {'type': '公交', 'duration_min': 31, 'line': '合成线路', 'polyline': line,
             'geometry_segments': [line], 'steps': [{'instruction': '合成换乘', 'polyline': line}]}
    j['arrival_plan'] = {'status': 'verified', 'routes': [route], 'recommended': route,
                         'origin': '合成站', 'destination': '合成城'}
    tr = {'request_kind': 'itinerary', 'travel_stage': 'choosing', 'itinerary': j}
    frozen = deepcopy(tr)
    snap = presentation_snapshot({'tool_result': tr, 'intent': 'travel_planning'})
    assert snap == _presentation(snap)
    assert tr == frozen
    assert len(json.dumps(snap).encode()) < 30000
    view = snap['tool_result']['itinerary']
    assert view['choice_progress'] == j['choice_progress']
    assert view['days'] and view['arrival_plan']['routes'][0]['steps'][0]['instruction'] == '合成换乘'
    assert line not in json.dumps(view)
    assert view['history_scope'] == 'arrival_directions'
    tr['origin_kind'] = 'current'
    assert presentation_snapshot({'tool_result': tr})['presentation_status'] == 'omitted_private_location'


def assert_history_recovery(agent, uid, cid, tmp_path, monkeypatch):
    from agent.trace import Trace
    from agent.travel.public_plan import archived_day_map
    from server import conversation_archive, public_plan_archive
    import json
    import paths
    import sqlite3

    memory = agent.short_term_memory
    db = agent._dialogue_store.path
    archive = memory.get_archived_history(cid, user_id=uid)
    last = archive[-1]['metadata']
    assert last.get('public_plan_ref')
    original = last['presentation']['tool_result']['itinerary']
    last['presentation'] = {'schema_version': 1, 'presentation_status': 'omitted_size_limit',
                            'tool_result': {'request_kind': 'itinerary', 'routes': [],
                                            'code': 'HISTORY_PRESENTATION_TOO_LARGE'}}
    root = tmp_path / 'reports'
    monkeypatch.setattr(paths, 'REPORTS_DIR', root)
    url = '/api/reports/by-user/' + uid + '/2026/12/travel_plan_20261201_101010_' + 'a'*14 + '.html'
    f = root / url.removeprefix('/api/reports/')
    f.parent.mkdir(parents=True)
    f.write_text('synthetic', encoding='utf-8')
    last['personalization'] = {'travel_stage': 'confirmed', 'html_report_url': url}
    last['command_result'] = {'payload': {'polyline': 'private-must-not-read'}}
    snapshot = archived_day_map(db, uid, cid, last)
    view = snapshot['tool_result']['itinerary']
    assert view['history_scope'] == 'public_days'
    assert 'arrival_plan' not in view and 'private-' not in json.dumps(view)
    assert len(view['days']) == 2 and sum(len(day['legs']) for day in view['days']) == 4
    assert view['choice_progress']['confirmed'] == 6 and not view.get('choice_stage')
    assert all(p['selection_status'] == 'user_confirmed' for d in view['days'] for p in d['places'])
    assert [r['polyline'] for day in view['days'] for leg in day['legs'] for r in leg['routes']] == [
        r['polyline'] for day in original['days'] for leg in day['legs'] for r in leg['routes']]
    assert archived_day_map(db, 'another-user', cid, last) is None
    assert archived_day_map(db, uid, 'another-conversation', last) is None
    for key in ('task_version', 'payload_sha256', 'state_revision', 'task_id'):
        tampered = deepcopy(last)
        ref = tampered['public_plan_ref']
        ref[key] = ref[key] + 1 if type(ref[key]) is int else 'b' * 64
        assert archived_day_map(db, uid, cid, tampered) is None
    for status in ('omitted_private_location', 'other', None):
        bad = deepcopy(last)
        bad['presentation']['presentation_status'] = status
        assert archived_day_map(db, uid, cid, bad) is None
    assert archived_day_map(db, uid, cid, dict(last, personalization={'travel_stage': 'choosing'})) is None

    # Simulate a pre-release archive in a separate test database; no history mutation on read.
    monkeypatch.setattr(conversation_archive, 'archive_path', lambda: memory.db_path)
    monkeypatch.setattr(public_plan_archive, 'state_path', lambda: db)
    with sqlite3.connect(memory.db_path) as con:
        con.execute('UPDATE conversations SET payload=? WHERE conversation_id=?', (json.dumps(archive), cid))
    assert conversation_archive.read_history(uid, cid)[-1]['metadata']['presentation'] == snapshot
    assert memory.get_archived_history(cid, user_id=uid)[-1]['metadata']['presentation'] == last['presentation']
    answer = agent._existing_travel_report_response(uid, '打开这份行程报告', cid, Trace())
    assert answer.personalization_info.get('html_report_url') == url
    assert '未重新查询' in answer.message and '重新规划' not in answer.message
    assert not answer.tool_result, 'existing report must not turn into a fresh plan'
    answer = agent._existing_itinerary_routes_response(uid, '查看行程地图', cid, Trace())
    assert answer.tool_result['itinerary']['history_scope'] == 'public_days'
    assert '4/4' in answer.message
    assert 'private-' not in answer.message
    for suffix in ('/../../other.html', '?other=1', '#login'):
        bad = deepcopy(archive)
        bad[-1]['metadata']['personalization']['html_report_url'] = url + suffix
        with monkeypatch.context() as p:
            p.setattr(memory, 'get_archived_history', lambda *a, **kw: bad)
            answer = agent._existing_travel_report_response(uid, '打开行程报告', cid, Trace())
            assert not (answer.personalization_info or {}).get('html_report_url')
    with monkeypatch.context() as p:
        p.setattr(memory, 'get_archived_history', lambda *a, **kw: archive + [
            {'role': 'user', 'content': '第1天第2站改为：新地点'}])
        answer = agent._existing_travel_report_response(uid, '打开行程报告', cid, Trace())
        assert not (answer.personalization_info or {}).get('html_report_url')
    f.unlink()
    answer = agent._existing_travel_report_response(uid, '打开行程报告', cid, Trace())
    assert not (answer.personalization_info or {}).get('html_report_url')
    assert '重新规划' not in answer.message


@pytest.mark.parametrize('text', ['这站换成雷峰塔', '把这一站改为雷峰塔。', '我想把这站改成雷峰塔吧',
                                  '请帮我把当前站换成雷峰塔', '第1天第2站改成雷峰塔。'])
def test_explicit_current_stop_edit_requires_no_retyped_day_or_slot(pending, text):
    planned = edit(pending, text)
    assert planned and planned.rule == 'itinerary_pending_replacement'
    change = planned.itinerary_change
    assert (change['day_index'], change['place_index'], change['name']) == (1, 2, '雷峰塔')
    changed = apply_itinerary_change(pending, change)['itinerary']
    assert '2' not in changed['confirmed_places']['1']
    assert '1' not in changed['day_stops']


@pytest.mark.parametrize('name', ['苏州博物馆', '我家12号楼', '雷峰塔和断桥', '雷峰塔还是断桥', '雷峰塔然后去别处',
                                  '随便', '景点全名', '雷峰塔可以吗', '室友家', '地址待补充', '西湖景区', '再去雷峰塔'])
def test_current_edit_cannot_write_questions_private_addresses_or_multiple_changes(pending, name):
    for text in ['这一站换成' + name, '第1天第2站改为：' + name]:
        result = edit(pending, text)
        assert not (result and result.itinerary_change), text


def test_current_edit_does_not_steal_another_form_or_stale_context(pending):
    for case in ('other', 'stale', 'intake', 'slot', 'over'):
        task = deepcopy(pending)
        state = {'active_domain': 'travel', 'task_envelopes': {'travel': task}}
        if case == 'other':
            state['active_domain'] = 'energy'
        if case == 'stale':
            task['version'] += 1
        if case == 'intake':
            state['travel_intake'] = {'queue': ['origin']}
        if case == 'slot':
            state['expected_slot'] = 'days'
        if case == 'over':
            task['itinerary']['journey'].pop('choice_stage')
        result = itinerary_turn(state, '这站换成雷峰塔', user_id='u', conversation_id='c')
        assert not (result and result.itinerary_change)


def test_saved_candidate_prompt_is_actionable_with_no_choice_or_one_address(pending):
    from agent.travel.itinerary import pending_stop_prompt
    j = pending['itinerary']['journey']
    target = {'day': 1, 'place_index': 2}
    entry = j['days'][0]['unresolved_places'][0]
    entry.update(candidate_alternatives=[], candidate_scope='distinct_sites')
    missing = pending_stop_prompt(j, target)
    assert '第1天第2站改为' in missing and '已选「西湖」' in missing
    entry.update(candidate_alternatives=[{'name': '雷峰塔'}], candidate_scope='address_check')
    check = pending_stop_prompt(j, target)
    assert '雷峰塔' in check and '地址' in check and '没有唯一匹配' not in check


def test_edit_preserves_a_different_city_and_explicit_day_constraints(pending):
    m = pending['itinerary']
    m['base_city'] = '苏州'
    m.update(day_stops={'1': {'stops': ['杭州', '西湖', '旧点位', '断桥'], 'source': 'user_update'},
                        '2': {'stops': ['杭州'], 'source': 'user_update'}})
    after = apply_itinerary_change(pending, edit(pending).itinerary_change)['itinerary']
    assert after['day_stops']['1']['stops'] == ['杭州', '西湖', '雷峰塔', '断桥']
    assert after['day_stops']['2'] == m['day_stops']['2']
    assert after['proposal']['days'][1] == m['proposal']['days'][1]

