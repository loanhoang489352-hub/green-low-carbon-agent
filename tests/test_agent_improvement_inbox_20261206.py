import sqlite3

from agent.experience import ExperienceStore


RUN_ID = 'a' * 32


def test_feedback_run_binding_queues_and_retracts_private_inbox(tmp_path, monkeypatch):
    import feedback.feedback_manager as feedback
    import agent.experience as experience

    run_db = tmp_path / 'dialogue_state.db'
    with sqlite3.connect(run_db) as db:
        db.execute('CREATE TABLE agent_runs(run_id TEXT,user_id TEXT,conversation_id TEXT,status TEXT)')
        db.execute("INSERT INTO agent_runs VALUES(?,?,?,?)", (RUN_ID, 'u', 'c', 'done'))
        db.execute('CREATE TABLE agent_run_steps(run_id TEXT,step_index INTEGER,category TEXT)')
        db.execute('INSERT INTO agent_run_steps VALUES(?,?,?)', (RUN_ID, 1, 'review'))
    feedback_db = tmp_path / 'feedback.db'
    with sqlite3.connect(feedback_db) as db:
        db.execute('CREATE TABLE message_feedback(id INTEGER PRIMARY KEY AUTOINCREMENT,message_id TEXT,user_id TEXT,'
                   'conversation_id TEXT,feedback_type TEXT,reason TEXT,comment TEXT,created_at TEXT,'
                   'UNIQUE(message_id,user_id,feedback_type))')
    store = ExperienceStore(tmp_path / 'agent_experience.db')
    monkeypatch.setattr(experience, 'ExperienceStore', lambda: store)
    monkeypatch.setattr(feedback, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(feedback, 'DB_PATH', str(feedback_db))
    monkeypatch.setattr(feedback.FeedbackManager, '_initialized', False)
    manager = feedback.FeedbackManager()
    monkeypatch.setattr(manager, '_publish_feedback_event', lambda *args: None)

    bad = manager.add_feedback('m1', 'other', 'c', 'dislike', run_id=RUN_ID)
    assert bad['success'] is False
    bad = manager.add_feedback('m1', 'u', 'other', 'dislike', run_id=RUN_ID)
    assert bad['success'] is False
    saved = manager.add_feedback('m1', 'u', 'c', 'dislike', reason='private correction', run_id=RUN_ID)
    assert saved['success'] and store.inbox_summary()['pending'] == 1
    with sqlite3.connect(store.path) as db:
        row = db.execute('SELECT run_id,status,last_observed_step FROM improvement_inbox').fetchone()
        serialized = str(db.execute('SELECT * FROM improvement_inbox').fetchall())
    assert row == (RUN_ID, 'pending', 'review')
    assert 'private correction' not in serialized
    with sqlite3.connect(feedback_db) as db:
        assert db.execute('PRAGMA table_info(message_feedback)').fetchall()[-1][1] == 'run_id'
    removed = manager.add_feedback('m1', 'u', 'c', 'remove_dislike', run_id=RUN_ID)
    assert removed['success'] and store.inbox_summary()['retracted'] == 1


def test_triage_rejects_mismatched_explicit_run_link(tmp_path):
    feedback, runs = tmp_path / 'feedback.db', tmp_path / 'runs.db'
    with sqlite3.connect(feedback) as db:
        db.execute('CREATE TABLE message_feedback(id INTEGER,user_id TEXT,conversation_id TEXT,feedback_type TEXT,run_id TEXT)')
        db.execute("INSERT INTO message_feedback VALUES(1,'u','c','dislike',?)", ('b' * 32,))
    with sqlite3.connect(runs) as db:
        db.execute('CREATE TABLE agent_runs(run_id TEXT,user_id TEXT,conversation_id TEXT,status TEXT)')
        db.execute('INSERT INTO agent_runs VALUES(?,?,?,?)', (RUN_ID, 'u', 'c', 'done'))
        db.execute('CREATE TABLE agent_run_steps(run_id TEXT,category TEXT)')
    report = tmp_path / 'failed.xml'
    report.write_text('<testsuite><testcase classname="a" name="b"><failure/></testcase></testsuite>')
    store = ExperienceStore(tmp_path / 'experience.db')
    import pytest
    with pytest.raises(ValueError, match='negative user correction'):
        store.record_triaged_case(lesson_code='travel_recheck_recommendation', case_id='case1',
            feedback_db=feedback, feedback_id=1, run_db=runs, run_id=RUN_ID,
            user_id='u', conversation_id='c', junit_report=report, junit_case='a::b')
