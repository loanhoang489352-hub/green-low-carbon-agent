"""Final public snapshot comparisons, separate from acquisition and delivery."""
from copy import deepcopy
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import os
import subprocess
import sys

import pytest

from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_public_observations_loop23 import journal_case
from tests.test_public_plan_snapshot_loop25 import snapshot_case
from tests.test_itinerary_revision_loop20 import observed_work


@pytest.fixture
def final_pair(snapshot_case):
    from agent.run_context import RunContext, activate_run
    case = snapshot_case
    case.left = case.commit()
    case.journal.start('right-run', 'synthetic-a', 'synthetic-chat')
    case.right_context = RunContext('synthetic-a', 'synthetic-chat')
    case.right_context.run_id = 'right-run'; case.right_context.journal = case.journal
    def commit_right(change=None):
        state = case.store.load_for_update('synthetic-a', 'synthetic-chat')
        if change: change(state['task_envelopes']['travel'])
        with activate_run(case.right_context):
            case.store.save('synthetic-a', 'synthetic-chat', state, final_public_plan=True)
        return case.journal.public_plan('synthetic-a', 'synthetic-chat', 'right-run')
    case.commit_right = commit_right
    def compare(**changes):
        args = dict(user_id='synthetic-a', conversation_id='synthetic-chat',
                    left_run_id='synthetic-run', right_run_id='right-run')
        args.update(changes)
        return case.journal.compare_public_plans(**args)
    case.compare = compare
    return case


def test_equal_final_public_values_do_not_become_changes_from_new_run_references(final_pair):
    case = final_pair; case.commit_right()
    value = case.compare()
    assert value['comparison_status'] == 'same_task' and value['public_projection_equal'] is True
    assert value['task_version_equal'] is True
    assert value['left']['payload_sha256'] != value['right']['payload_sha256']
    assert value['acquisitions']['literal_reference_equality'] is False
    assert all(slot['public_equal'] for day in value['days'] for slot in day['places'] + day['legs'])


def test_real_day_edit_compares_immutable_final_public_versions(runtime):
    from agent.run_journal import RunJournal
    first = runtime.agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True, command_id='e'*32)
    second = runtime.agent.chat_enhanced('synthetic-a', '第2天改成博物馆', conversation_id=first.conversation_id, command_id='f'*32)
    value = RunJournal(runtime.agent._dialogue_store).compare_public_plans('synthetic-a', first.conversation_id,
        first.personalization_info['run']['run_id'], second.personalization_info['run']['run_id'])
    assert value['comparison_status'] == 'same_task' and value['task_version_equal'] is False
    assert value['left']['state_revision'] < value['right']['state_revision']
    assert value['left']['response_delivery'] == value['right']['response_delivery'] == 'unknown'
    first_day = next(day for day in value['days'] if day['day'] == 1)
    assert first_day['public_equal'] is True


def rewrite_snapshot(case, change, run_id='right-run', **binding):
    from agent.travel.public_plan import encode_snapshot
    snapshot = case.journal.public_plan('synthetic-a', 'synthetic-chat', run_id)
    payload = deepcopy(snapshot['payload']); change(payload)
    fields = {key: snapshot[key] for key in ('task_id', 'task_version', 'state_revision')}
    fields.update(binding)
    record = encode_snapshot(run_id, **fields, payload=payload)
    with sqlite3.connect(case.store.path) as conn:
        conn.execute('UPDATE agent_public_plan_snapshots SET task_id=?,task_version=?,state_revision=?,payload_json=?,payload_sha256=? WHERE run_id=?',
            (*[record[key] for key in ('task_id','task_version','state_revision','payload_json','payload_sha256')], run_id))


def test_original_geometry_times_privacy_and_fresh_process_reader(final_pair, tmp_path):
    case = final_pair; case.commit_right(); value = case.compare()
    day = value['days'][0]
    original = case.left['payload']['days'][0]
    assert day['metadata']['left']['day_observed_at'] == original['day_observed_at']
    assert day['places'][0]['left']['point'] == original['places'][0]['point']
    assert day['legs'][0]['left']['routes'] == original['legs'][0]['routes']
    text = json.dumps(value, ensure_ascii=False)
    for forbidden in ('owner_epoch','claim_token','private-synthetic','requested_name','address','queried_at','budget_json'):
        assert forbidden not in text
    script = "import json,sys;from types import SimpleNamespace;from agent.run_journal import RunJournal;print(json.dumps(RunJournal(SimpleNamespace(path=sys.argv[1])).compare_public_plans('synthetic-a','synthetic-chat','synthetic-run','right-run')))"
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'), TMP=str(tmp_path), TEMP=str(tmp_path))
    output = subprocess.check_output([sys.executable,'-c',script,str(case.store.path)],env=env,text=True,timeout=20)
    assert json.loads(output) == value


def test_self_and_reverse_comparisons_preserve_order_and_isolate_values(final_pair):
    case = final_pair; case.commit_right()
    direct = case.compare(); reverse = case.compare(left_run_id='right-run',right_run_id='synthetic-run')
    assert direct['left'] == reverse['right'] and direct['right'] == reverse['left']
    self_value = case.compare(right_run_id='synthetic-run')
    assert self_value['public_projection_equal'] and self_value['acquisitions']['literal_reference_equality']
    self_value['days'][0]['places'][0]['left']['point']['name'] = 'private-synthetic'
    assert self_value['days'][0]['places'][0]['right']['point']['name'] != 'private-synthetic'
    assert case.compare() == direct


@pytest.mark.parametrize('changes',[{'user_id':'synthetic-b'},{'conversation_id':'foreign'},
    {'left_run_id':'missing'},{'right_run_id':'missing'},{'left_run_id':'missing','right_run_id':'missing'}])
def test_unknown_or_foreign_scope_returns_no_side(final_pair, changes):
    assert final_pair.compare(**changes) is None


@pytest.mark.parametrize('column,value',[('user_id','synthetic-b'),('conversation_id','foreign')])
def test_one_foreign_side_prevents_other_payload_decoding(final_pair,column,value):
    case = final_pair; case.commit_right()
    with sqlite3.connect(case.store.path) as conn:
        conn.execute('UPDATE agent_runs SET '+column+'=? WHERE run_id=?',(value,'right-run'))
        conn.execute("UPDATE agent_public_plan_snapshots SET payload_json='private-invalid' WHERE run_id='synthetic-run'")
    assert case.compare() is None


@pytest.mark.parametrize('run_id',[None,True,1,'','a'*81,'invalid id','../db'])
def test_invalid_identity_rejected_before_database(final_pair,run_id,monkeypatch):
    monkeypatch.setattr(sqlite3,'connect',lambda *a,**k:pytest.fail('invalid identity opened DB'))
    with pytest.raises(ValueError):final_pair.compare(left_run_id=run_id)


def test_owned_missing_final_and_legacy_schema_are_not_deletions(final_pair,tmp_path):
    case = final_pair; value = case.compare()
    assert value['comparison_status'] == 'missing_final_snapshot' and value['days'] == []
    assert value['right']['snapshot_status'] == 'not_committed' and value['public_projection_equal'] is None
    assert value['right']['task_id'] is None and value['left']['snapshot_status'] == 'available'
    assert 'not_absence_of_state' in value['missing_snapshot_semantics']
    from agent.run_journal import RunJournal
    missing = tmp_path/'missing.db'; reader = RunJournal(SimpleNamespace(path=missing))
    assert reader.compare_public_plans('a','c','left','right') is None and not missing.exists()
    old = tmp_path/'old.db'
    with sqlite3.connect(old) as conn:
        conn.execute('CREATE TABLE agent_runs(run_id TEXT,user_id TEXT,conversation_id TEXT,status TEXT)')
        conn.executemany('INSERT INTO agent_runs VALUES(?,?,?,?)',[('left','a','c','done'),('right','a','c','interrupted')])
    before = old.read_bytes(); result = RunJournal(SimpleNamespace(path=old)).compare_public_plans('a','c','left','right')
    assert result['comparison_status'] == 'missing_final_snapshot' and result['left']['snapshot_id'] is None
    assert old.read_bytes() == before


def test_different_task_versions_are_not_aligned(final_pair):
    case = final_pair; case.commit_right()
    rewrite_snapshot(case,lambda p:None,task_id='different-task')
    value = case.compare()
    assert value['comparison_status'] == 'different_tasks'
    assert value['days'] == value['headers'] == [] and value['public_projection_equal'] is None
    assert value['acquisitions']['left'] is None and value['task_version_equal'] is None


@pytest.mark.parametrize('field',['point_time','day_time','numeric_representation','selection','geometry'])
def test_original_source_time_numeric_selection_and_geometry_changes_are_visible(final_pair,field):
    case = final_pair; case.commit_right()
    def change(payload):
        day = payload['days'][0]
        if field == 'point_time':day['places'][0]['point']['verified_at'] = '2026-11-02T01:02:03Z'
        elif field == 'day_time':day['day_observed_at'] = 1800000000
        elif field == 'selection':day['places'][0]['point']['selection_status'] = 'user_confirmed'
        elif field == 'geometry':day['legs'][0]['routes'][0]['polyline'] = '120.15,30.25;120.16,30.26'
        else:
            route = day['legs'][0]['routes'][0]
            route['distance_km'] = 120.0
    if field == 'numeric_representation':
        def unreferenced_integer(payload):
            payload['acquisitions_for_task_version'] = []
            for day in payload['days']:
                for item in day['places'] + day['legs']:item['acquisition_ids'] = []
            payload['days'][0]['legs'][0]['routes'][0]['distance_km'] = 120
        rewrite_snapshot(case,unreferenced_integer,run_id='synthetic-run')
    rewrite_snapshot(case,change)
    value = case.compare()
    assert value['task_version_equal'] is True and value['public_projection_equal'] is False
    assert value['days'][0]['public_equal'] is False


def test_partial_slot_omission_and_reorder_do_not_infer_poi_deletion_or_stitch_roads(final_pair):
    case = final_pair
    def change(task):
        day = task['itinerary']['journey']['days'][0]
        day['places'].reverse()
        for index,point in enumerate(day['places'],1):point['place_index'] = index
        day['legs'] = []; task['itinerary']['journey']['coverage'].update(legs_verified=0,partial=True)
    case.commit_right(change); value = case.compare(); day = value['days'][0]
    assert value['alignment'] == 'day_and_position_not_poi_identity'
    assert all(slot['public_equal'] is False for slot in day['places'])
    assert day['legs'][0]['relation'] == 'only_left_public_entry' and day['legs'][0]['right'] is None
    assert next(h for h in value['headers'] if h['field']=='availability')['right'] == 'partial_public_coverage'
    assert 'deleted' not in json.dumps(value) and 'moved' not in json.dumps(value)


@pytest.mark.parametrize('corrupt',['payload','hash','receipt','observation','status','oversize'])
def test_corrupt_either_side_fails_closed_with_safe_error(final_pair,corrupt):
    from agent.run_journal import RunJournalUnavailable
    from agent.travel.public_plan import MAX_PLAN_BYTES
    case = final_pair; case.commit_right()
    with sqlite3.connect(case.store.path) as conn:
        if corrupt == 'payload':conn.execute("UPDATE agent_public_plan_snapshots SET payload_json='private-synthetic'")
        elif corrupt == 'hash':conn.execute("UPDATE agent_public_plan_snapshots SET payload_sha256='bad'")
        elif corrupt == 'receipt':conn.execute('DELETE FROM agent_state_commits')
        elif corrupt == 'observation':conn.execute("UPDATE agent_run_observations SET payload_sha256='bad'")
        elif corrupt == 'status':conn.execute("UPDATE agent_runs SET status='private-synthetic'")
        else:conn.execute('UPDATE agent_public_plan_snapshots SET payload_json=?',('x'*(MAX_PLAN_BYTES+1),))
    with pytest.raises(RunJournalUnavailable) as error:case.compare()
    assert 'private-synthetic' not in str(error.value)


def test_reader_is_one_query_only_transaction_without_schema_or_agent_initialization(final_pair,monkeypatch):
    case = final_pair; case.commit_right(); trace = []; original = sqlite3.connect; connections = []
    def connect(path,*args,**kwargs):
        assert str(path).endswith('?mode=ro') and kwargs.get('uri') is True
        conn = original(path,*args,**kwargs); connections.append(conn)
        def authorizer(action,*args):
            assert action not in {sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,
                sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_ALTER_TABLE}
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorizer); conn.set_trace_callback(trace.append); return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    monkeypatch.setattr(case.store,'_connect',lambda:pytest.fail('writer initialized'))
    monkeypatch.setattr(case.journal,'_connection',lambda:pytest.fail('schema initialized'))
    assert case.compare()['public_projection_equal'] is True
    assert len(connections) == 1 and trace.count('BEGIN') == 1
    assert any('query_only=ON' in sql for sql in trace)


def test_concurrent_status_change_is_visible_only_in_next_paired_read(final_pair,monkeypatch):
    case = final_pair; case.commit_right(); original = sqlite3.connect; fired = []; errors = []
    with original(case.store.path) as conn:assert conn.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
    def connect(*args,**kwargs):
        conn = original(*args,**kwargs)
        if kwargs.get('uri'):
            def trace(sql):
                if sql.startswith('SELECT snapshot_id,run_id') and not fired:
                    fired.append(True)
                    try:
                        with original(case.store.path) as writer:writer.execute("UPDATE agent_runs SET status='failed' WHERE run_id='right-run'")
                    except BaseException as error:errors.append(error)
            conn.set_trace_callback(trace)
        return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    first = case.compare(); assert fired and not errors
    assert first['right']['run_status'] == 'done'
    second = case.compare(); assert second['right']['run_status'] == 'failed'
    assert second['right']['response_delivery'] == 'unknown' and second['public_projection_equal'] is True


def test_real_navigation_has_state_but_no_new_final_snapshot(runtime):
    from agent.run_journal import RunJournal
    first = runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    before = len(runtime.model.calls),len(runtime.provider.requests)
    second = runtime.agent.chat_enhanced('synthetic-a','第1天怎么安排',conversation_id=first.conversation_id,command_id='f'*32)
    assert second.personalization_info['understanding']['act'] == 'clarify'
    value = RunJournal(runtime.agent._dialogue_store).compare_public_plans('synthetic-a',first.conversation_id,
        first.personalization_info['run']['run_id'],second.personalization_info['run']['run_id'])
    assert value['comparison_status'] == 'missing_final_snapshot' and value['days'] == []
    assert value['right']['run_status'] == 'waiting_user' and value['right']['snapshot_status'] == 'not_committed'
    assert before == (len(runtime.model.calls),len(runtime.provider.requests))


@pytest.mark.parametrize('shape',['one_point','no_evidence','unplanned_day'])
def test_partial_and_empty_snapshot_presence_changes_keep_unknowns(final_pair,shape):
    case = final_pair
    def change(task):
        journey = task['itinerary']['journey']; day = journey['days'][0]
        journey['coverage'].update(partial=True,legs_verified=0)
        if shape == 'unplanned_day':
            task['itinerary']['duration_days'] = 2
            journey['coverage']['unplanned_days'] = 1
            journey['days'].append({'day':2,'places':[],'legs':[],'unresolved_places':[],
                'unloaded_place_count':0,'unloaded_leg_count':0})
            day['legs'] = []
        else:
            day['places'] = day['places'][:1] if shape == 'one_point' else []
            day['legs'] = []; journey['coverage']['places_verified'] = len(day['places'])
    case.commit_right(change); value = case.compare()
    assert value['public_projection_equal'] is False
    availability = next(row['right'] for row in value['headers'] if row['field']=='availability')
    assert availability == ('no_public_evidence' if shape=='no_evidence' else 'partial_public_coverage')
    if shape == 'unplanned_day':
        assert value['days'][1]['relation'] == 'only_right_public_entry'
        assert value['days'][1]['places'] == [] and value['days'][1]['metadata']['left'] is None
    else:
        slot = value['days'][0]['places'][-1]
        assert slot['relation'] == 'only_left_public_entry' and slot['right'] is None and slot['public_equal'] is None
