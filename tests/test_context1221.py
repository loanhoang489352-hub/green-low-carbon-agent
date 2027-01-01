import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from agent.routing.demand import advance_state
from agent.travel.journey import build_journey
from server.stream_runs import STATUS_DONE, STATUS_INTERRUPTED, execute_run
from tests import test_experience_chat_entry_20261028 as chat_fixtures
from tests import test_itinerary_journey_20261029 as journey_fixtures
from tests import test_stream_runs as run_fixtures
from tests.test_itinerary_followup_20261029 import base_state, decide
from tests.test_stream_runs import _FakeAgent

chat = chat_fixtures.chat
store = run_fixtures.store
journey_provider = journey_fixtures.journey_provider


def blocked():
    state = base_state()
    task = state['task_envelopes']['travel']
    points = [{'place_index': n, 'selection_status': 'user_confirmed'} for n in (1, 2, 3)]
    task['itinerary'].update(
        confirmed_places={'2': {str(p['place_index']): p for p in points}},
        proposal={'schema_version': 1, 'days': [{'day': 2, 'stops': [{'name': '公园'}]}]},
        journey={
            'task_id': task['task_id'],
            'task_version': task['version'],
            'choice_stage': 'missing',
            'days': [
                {'day': 1, 'places': [], 'requested_places': []},
                {'day': 2, 'places': points, 'requested_places': ['甲馆', '乙园', '丙塔']},
            ],
        },
    )
    return state


def test_ambiguous_confirmation_does_not_erase_trip():
    state = blocked()
    old = deepcopy(state['task_envelopes']['travel'])
    for text in ['这不是已经选了吗？', '确认', '当前对话的上下文有问题', '是', '确认', '还差什么', '继续']:
        decision = decide(state, text)
        assert decision and decision.act == 'clarify'
        assert '第1天' in decision.question and '第2天' in decision.question and '3' in decision.question
        state = advance_state(state, decision, text)
        assert state['task_envelopes']['travel'] == old


@pytest.mark.parametrize(
    'text', ['取消行程', '帮我规划另一次旅行', '换个话题', '为什么要节能', '确认取消', '继续解释电费']
)
def test_unrelated(text):
    decision = decide(blocked(), text)
    assert not decision or decision.rule != 'itinerary_progress'


def test_identity_and_version():
    state = blocked()
    assert decide(state, '确认', user_id='other') is None
    assert decide(state, '确认', conversation_id='other') is None
    task = state['task_envelopes']['travel']
    task['version'] += 1
    assert decide(state, '确认') is None


def test_fill_gap_keeps_other_day():
    state = realistic_gap()
    old = deepcopy(state['task_envelopes']['travel']['itinerary'])
    msg = '第1天去博物馆'
    updated = advance_state(state, decide(state, msg), msg)['task_envelopes']['travel']['itinerary']
    assert updated['day_stops']['1']['stops'] == ['博物馆']
    assert updated['confirmed_places'] == old['confirmed_places']
    assert updated['proposal']['days'][1:] == old['proposal']['days']


def test_no_reopen_after_interrupt(store):
    sid, _ = store.start_run('owner', 'one', {'message': 'test'})
    store.update_run(sid, status='running')
    store.append_delta(sid, 'saved')
    store.finish_run(sid, STATUS_INTERRUPTED)
    store.update_run(sid, status='running')
    store.append_partial(sid, 'late')
    store.finish_run(sid, STATUS_DONE, result={'message': 'late'})
    assert store.get_run(sid)['status'] == STATUS_INTERRUPTED
    assert store.get_run(sid)['partial_text'] == 'saved'


def test_only_one_worker_claims(store):
    sid, _ = store.start_run('owner', 'two', {'message': 'test'})
    agent = _FakeAgent()

    def invoke():
        execute_run(sid, 'owner', {'message': 'test'}, agent, threading.Event(), store=store)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: invoke(), range(2)))
    assert agent.calls == 1
    assert sum(e['type'] == 'result' for e in store.events_since(sid)) == 1


def test_progress_through_chat_and_reopen(chat):
    from agent.routing import DialogueStateStore

    agent, provider = chat
    uid = 'synthetic-a'
    first = agent.chat_enhanced(uid, '从上海虹桥站去杭州玩两天', start_new=True)
    cid = first.conversation_id
    store = agent._dialogue_store
    state = store.load(uid, cid)
    state.pop('travel_intake', None)
    state.pop('dialogue_act', None)
    state['expected_slot'] = None
    task = state['task_envelopes']['travel']
    model = blocked()['task_envelopes']['travel']['itinerary']
    model['journey'].update(task_id=task['task_id'], task_version=task['version'])
    task['itinerary'] = model
    store.save(uid, cid, state)
    baseline = store.load(uid, cid)['task_envelopes']['travel']
    for text in ('这不是已经选完景点了吗', '确认', '请记录这段对话为异常对话，当前上下文存在问题', '是'):
        answer = agent.chat_enhanced(uid, text, cid)
        assert '第1天' in answer.message and '第2天已确认3个地点' in answer.message
        if '记录' in text:
            assert '没有自动提交' in answer.message
        assert DialogueStateStore(store.path).load(uid, cid)['task_envelopes']['travel'] == baseline
    assert not provider.requests


def test_cancel_or_interruption_mid_generation(store):
    sid, _ = store.start_run('owner', 'slow', {'message': 'test'})
    started, release = threading.Event(), threading.Event()

    class Slow(_FakeAgent):
        def chat_enhanced(self, *args, **kwargs):
            started.set()
            assert release.wait(5)
            return super().chat_enhanced(*args, **kwargs)

    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(
            execute_run,
            sid,
            'owner',
            {'message': 'test'},
            Slow(pieces=(), steps=()),
            threading.Event(),
            store=store,
        )
        try:
            assert started.wait(5)
            store.finish_run(sid, STATUS_INTERRUPTED)
        finally:
            release.set()
        job.result(timeout=5)
    assert store.get_run(sid)['status'] == STATUS_INTERRUPTED
    assert not [e for e in store.events_since(sid) if e['type'] in ('result', 'error')]


def test_edit_during_lodging_form_keeps_queue_and_avoids_providers(chat, monkeypatch):
    from tests.test_itinerary_followup_20261029 import GOAL

    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'true')
    agent, provider = chat
    calls = []

    class Generator:
        def generate_with_llm(self, message, context):
            calls.append(context)
            return 'unexpected'

    agent.use_llm = True
    agent.response_generator = Generator()
    first = agent.chat_enhanced('synthetic-a', GOAL, start_new=True)
    cid = first.conversation_id

    def load():
        return agent._dialogue_store.load('synthetic-a', cid)

    before = load()
    result = agent.chat_enhanced('synthetic-a', '第二天改去苏州', cid)
    after = load()
    assert '第2天｜苏州' in result.message and '住宿' in result.message
    assert after['travel_intake']['queue'] == before['travel_intake']['queue']
    assert after['travel_intake']['attempts'] == before['travel_intake']['attempts']
    assert after['task_envelopes']['travel']['goal'] == GOAL
    assert not calls and not provider.requests


@pytest.mark.parametrize('stage,token', [('stop', '第1站'), ('hotel', '住宿')])
def test_pending_choice_does_not_confirm_for_user(stage, token):
    state = blocked()
    j = state['task_envelopes']['travel']['itinerary']['journey']
    j.update(choice_stage=stage, hotels=[{'id': 'demo'}])
    j['days'][0]['requested_places'] = ['公园']
    decision = decide(state, '确认')
    assert decision.act == 'clarify' and token in decision.question and not decision.itinerary_change


def test_wrong_owner_cannot_claim(store):
    sid, _ = store.start_run('owner', 'run', {'message': 'test'})
    assert not store.claim_run(sid, 'other')
    assert store.claim_run(sid, 'owner')
    assert not store.claim_run(sid, 'owner')


def realistic_gap():
    state = blocked()
    model = state['task_envelopes']['travel']['itinerary']
    names = ['西湖', '断桥', '灵隐寺']
    model['proposal'] = {
        'schema_version': 1,
        'assumptions': ['合成样例'],
        'days': [
            {'day': 2, 'city': '杭州', 'stops': [{'name': name, 'stay_minutes': 30} for name in names]}
        ],
    }
    model['journey']['days'][1]['requested_places'] = names
    for i, name in enumerate(names, 1):
        point = model['confirmed_places']['2'][str(i)]
        point.update(
            id=f'synthetic-id-{i}',
            name=name,
            requested_name=name,
            city='杭州',
            adcode='330106',
            status='verified',
            source='高德地点检索 API',
            lng=120.15,
            lat=30.26,
            provenance='user_confirmation',
        )
    return state


def test_gap_with_explicit_place_is_local_and_versioned():
    from agent.travel.itinerary import apply_itinerary_change

    state = realistic_gap()
    task = state['task_envelopes']['travel']
    text = '第一天去杭州博物馆，第二天不变'
    decision = decide(state, text)
    assert decision.rule == 'itinerary_fill_missing_day'
    updated = advance_state(state, decision, text)['task_envelopes']['travel']
    model = updated['itinerary']
    assert model['proposal']['days'][0] == {'day': 1, 'city': '杭州', 'stops': [{'name': '杭州博物馆'}]}
    assert model['proposal']['days'][1:] == task['itinerary']['proposal']['days']
    assert model['proposal']['assumptions'] == ['合成样例']
    assert model['confirmed_places'] == task['itinerary']['confirmed_places']
    assert updated['version'] == task['version'] + 1 and model['invalidated_days'] == [1]
    with pytest.raises(ValueError):
        apply_itinerary_change(updated, decision.itinerary_change)


def test_gap_through_chat_keeps_all_old_choices_and_requires_choice(chat, journey_provider, monkeypatch):
    from agent.routing import DialogueStateStore

    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'true')
    agent, _ = chat
    uid = 'synthetic-a'
    cid = agent.chat_enhanced(uid, '从上海虹桥站去杭州玩两天', start_new=True).conversation_id
    db = agent._dialogue_store
    state = db.load(uid, cid)
    for key in ('travel_intake', 'dialogue_act', 'expected_slot'):
        state.pop(key, None)
    task = state['task_envelopes']['travel']
    model = realistic_gap()['task_envelopes']['travel']['itinerary']
    model['journey'].update(task_id=task['task_id'], task_version=task['version'])
    task['itinerary'] = model
    db.save(uid, cid, state)
    calls = []

    class NoModel:
        def generate_with_llm(self, *args, **kwargs):
            calls.append('generation')
            return ''

    agent.use_llm = True
    agent.response_generator = NoModel()
    assert '第1天' in agent.chat_enhanced(uid, '还缺什么', cid).message
    answer = agent.chat_enhanced(uid, '第1天去杭州博物馆', cid)
    updated = DialogueStateStore(db.path).load(uid, cid)['task_envelopes']['travel']
    j = updated['itinerary']['journey']
    assert not calls, answer.message
    assert j['task_version'] == task['version'] + 1
    assert j['days'][0]['requested_places'] == ['杭州博物馆']
    assert j['choice_stage'] == 'stop'
    assert j['choice_progress'] == {'confirmed': 3, 'total': 4, 'remaining': 1}
    assert j['coverage']['unplanned_days'] == 0
    assert updated['itinerary']['confirmed_places'] == model['confirmed_places']
    assert '第1天' in answer.message and '第1站' in answer.message
    assert any(r['query'].get('keywords') == ['杭州博物馆'] for r in journey_provider.requests)
    assert '第1天第1站' in agent.chat_enhanced(uid, '确认', cid).message


def test_legacy_empty_day_should_not_be_complete(journey_provider):
    model = realistic_gap()['task_envelopes']['travel']['itinerary']
    model.pop('proposal')
    model.update(choice_first=True)
    result = build_journey(model, '## 第1天\n安顿好后就近休息\n## 第2天\n- 地点：西湖 → 断桥 → 灵隐寺')
    assert result['coverage']['unplanned_days'] == 1
    assert result['choice_stage'] == 'missing'


@pytest.mark.parametrize('text', ['第1天去我家', '第1天去公司', '第1天去待补充', '第1天去杭州博物馆或西湖'])
def test_ambiguous_or_private_place_does_not_mutate_gap(text):
    decision = decide(realistic_gap(), text)
    assert decision and not decision.itinerary_change


@pytest.mark.parametrize(
    'text',
    [
        '第一天不去杭州博物馆',
        '第1天去杭州博物馆，第二天去西湖',
        '如果第一天去杭州博物馆呢',
        '第1天去苏州',
        '第1天去苏州博物馆',
    ],
)
def test_no_direct_gap_merge_for_other_meanings(text):
    decision = decide(realistic_gap(), text)
    assert not decision or decision.rule != 'itinerary_fill_missing_day'


@pytest.mark.parametrize(
    'text',
    [
        '我已经选好了呀',
        '为什么又让我选景点？',
        '这趟还差啥',
        '还需要我确认什么',
        '不是都选完了吗？',
        '这不是已经选完三站了吗？',
    ],
)
def test_natural_status_questions(text):
    decision = decide(realistic_gap(), text)
    assert decision and decision.rule == 'itinerary_progress' and not decision.itinerary_change


@pytest.mark.parametrize(
    'text', ['我选完空调了吗', '我确认电费了吗', '已经选好工作了吗', '确认付款', '好的，帮我订酒店']
)
def test_do_not_capture_unrelated_confirmation(text):
    decision = decide(realistic_gap(), text)
    assert not decision or decision.rule != 'itinerary_progress'


def test_change_duration_keeps_live_approved_points_only():
    state = realistic_gap()
    task = state['task_envelopes']['travel']
    old = deepcopy(task['itinerary'])
    text = '延长到三天'
    state = advance_state(state, decide(state, text), text)
    model = state['task_envelopes']['travel']['itinerary']
    assert model['duration_days'] == 3
    assert model['confirmed_places'] == old['confirmed_places']
    assert model['proposal']['days'] == old['proposal']['days']
    assert model['invalidated_days'] == [3]
    model['day_suggestions']['3'] = {'source': 'assistant_proposal', 'text': '旧第三天'}
    model['day_stops']['3'] = {'stops': ['河坊街'], 'source': 'user_update'}
    model['confirmed_places']['3'] = {'1': {'id': 'old-third'}}
    text = '缩短到两天'
    state = advance_state(state, decide(state, text), text)
    model = state['task_envelopes']['travel']['itinerary']
    assert model['confirmed_places'] == old['confirmed_places']
    assert model['proposal']['days'] == old['proposal']['days']
    for key in ('day_stops', 'day_suggestions', 'confirmed_places'):
        assert '3' not in model[key]
    text = '再玩一天'
    model = advance_state(state, decide(state, text), text)['task_envelopes']['travel']['itinerary']
    assert '3' not in model['confirmed_places'] and '3' not in model['day_stops']


def test_same_duration_is_not_permission_to_change_last_day():
    state = realistic_gap()
    task = state['task_envelopes']['travel']
    text = '总共两天'
    result = advance_state(state, decide(state, text), text)['task_envelopes']['travel']
    assert result == task


def test_missing_day_inferred_only_after_question_in_its_own_session():
    state = realistic_gap()
    assert not decide(state, '去杭州博物馆')
    question = '还缺什么'
    state = advance_state(state, decide(state, question), question)
    assert not decide(state, '去杭州博物馆', user_id='other')
    assert not decide(state, '去杭州博物馆', conversation_id='different')
    for text in [
        '去苏州',
        '去西湖还是断桥',
        '去公司',
        '去西湖吗',
        '去西湖，然后去公司',
        '去我家',
        '去上海出差',
        '去吃饭',
    ]:
        decision = decide(state, text)
        assert not decision or not decision.itinerary_change
    follow = decide(state, '那就去杭州博物馆吧')
    assert follow and follow.rule == 'itinerary_fill_missing_day'
    task = advance_state(state, follow, follow.message)['task_envelopes']['travel']
    assert task['itinerary']['day_stops']['1']['stops'] == ['杭州博物馆']
    state['last_decision'] = {'rule': 'knowledge_followup', 'domain': 'general'}
    assert not decide(state, '去杭州博物馆')


def test_same_day_edit_cannot_mix_preserve_and_change():
    decision = decide(realistic_gap(), '第一天去西湖，第一天不变')
    assert not decision.itinerary_change


def test_duration_edit_refreshes_intake(chat, monkeypatch):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'true')
    agent, _ = chat
    uid = 'synthetic-a'
    cid = agent.chat_enhanced(uid, '从上海虹桥站去杭州玩两天', start_new=True).conversation_id
    before = agent._dialogue_store.load(uid, cid)
    assert 'lodging' in before['travel_intake']['queue']
    answer = agent.chat_enhanced(uid, '缩短到一天', cid)
    after = agent._dialogue_store.load(uid, cid)
    assert after['task_envelopes']['travel']['itinerary']['duration_days'] == 1
    assert after['travel_intake']['queue'] == ['trip_date']
    assert '住宿' not in answer.message


def test_style_card_survives_day_edit(chat, monkeypatch):
    from tests.test_itinerary_followup_20261029 import GOAL

    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'true')
    agent, _ = chat
    uid = 'synthetic-a'
    cid = agent.chat_enhanced(uid, GOAL, start_new=True).conversation_id
    style = agent.chat_enhanced(uid, '住宿你推荐', cid)
    assert style.personalization_info.get('trip_styles')
    answer = agent.chat_enhanced(uid, '第一天去杭州博物馆', cid)
    assert '杭州博物馆' in answer.message and '怎么逛' in answer.message
    assert answer.personalization_info['trip_styles'] == style.personalization_info['trip_styles']
    assert answer.personalization_info['travel_intake_queue'] == ['trip_style']


@pytest.mark.parametrize('mutation', ['false_version', 'duplicate_index', 'malformed_day', 'wrong_task'])
def test_progress_corruption_declines_to_guess(mutation):
    state = realistic_gap()
    j = state['task_envelopes']['travel']['itinerary']['journey']
    if mutation == 'false_version':
        j['task_version'] = True
    elif mutation == 'duplicate_index':
        j['days'][1]['places'].append({'place_index': 2, 'selection_status': 'user_confirmed'})
    elif mutation == 'malformed_day':
        j['days'][1]['places'] = [None]
    elif mutation == 'wrong_task':
        j['task_id'] = 'other'
    assert not decide(state, '确认')


@pytest.mark.parametrize(
    'department,short_message',
    [
        ('travel', '第1天去博物馆'),
        ('energy', '改为每月220度'),
        ('travel', '公交车上开空调吗'),
        ('energy', '出发前的设置'),
    ],
)
def test_delegate_honors_resolved_task_once(monkeypatch, department, short_message):
    from types import SimpleNamespace

    from agent.company import events
    from agent.company.delegate import run_department

    monkeypatch.setenv('AGENT_COMPANY', 'on')
    seen, calls = [], []
    args = ('synthetic-a', short_message, 'conversation-a')
    response = SimpleNamespace(message='done', trace=[])

    def handler(*received):
        calls.append(received)
        return response

    with events.emitter(lambda kind, data: seen.append((kind, data))):
        assert run_department(department, handler, None, args, {}) is response
    assert calls == [args]
    assert {data['department'] for kind, data in seen if kind == 'item'} == {department}


def test_unrecognized_resolved_department_does_not_run():
    from agent.company.orchestrator import CompanyOrchestrator

    with pytest.raises(ValueError):
        CompanyOrchestrator().handle(
            user_id='a', message='路线', conversation_id='c', adapter=None, resolved_department='arbitrary'
        )
