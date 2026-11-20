"""对话需求数据结构 + 状态推进 + 对话状态存储(与路由逻辑解耦)。"""
from dataclasses import asdict, dataclass, field
import json
import os
import sqlite3
from pathlib import Path
from copy import deepcopy

from agent.intent import IntentResult, IntentType


@dataclass
class Demand:
    domain: str = 'general'
    act: str = 'clarify'
    relation: str = 'new'
    intent: str = 'unknown'
    tasks: list = field(default_factory=list)
    question: str = ''
    source: str = 'rules'
    evidence: str = ''
    message: str = ''
    rule: str = ''
    routing: dict = field(default_factory=dict)
    itinerary_change: dict = field(default_factory=dict)
    # 单条日常低碳小建议(「根据我的画像推荐一个最适合我的低碳行动」)。
    # 与 energy_plan(完整家庭节能方案)区分:act 同为 explain/advise 类,
    # 只能靠这个显式标记让下游选对处理器。
    daily_action: bool = False

    def intent_result(self):
        return IntentResult(IntentType(self.intent), 0.0, [],
            {'understanding': asdict(self), 'confidence_calibrated': False},
            'clarification' if self.question else 'knowledge' if self.act == 'explain' else 'advice')


class DialogueStateStore:
    def __init__(self, path=None):
        from paths import DATA_DIR
        self.path = Path(path or DATA_DIR / 'dialogue_state.db')

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.execute('CREATE TABLE IF NOT EXISTS dialogue_state (user_id TEXT, conversation_id TEXT, state TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, revision INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id, conversation_id))')
            columns = {row[1] for row in conn.execute('PRAGMA table_info(dialogue_state)')}
            if 'revision' not in columns:
                # A second process may have migrated after our first observation.
                conn.execute('BEGIN IMMEDIATE')
                columns = {row[1] for row in conn.execute('PRAGMA table_info(dialogue_state)')}
                if 'revision' not in columns:
                    conn.execute('ALTER TABLE dialogue_state ADD COLUMN revision INTEGER NOT NULL DEFAULT 0')
                conn.commit()
            return conn
        except BaseException:
            conn.close()
            raise

    def _scope(self, user_id, conversation_id):
        return (os.path.normcase(str(self.path.resolve())), str(user_id), str(conversation_id))

    def load(self, user_id, conversation_id):
        from contextlib import closing
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT state FROM dialogue_state WHERE user_id=? AND conversation_id=?', (user_id, conversation_id)).fetchone()
            return json.loads(row[0]) if row else {}

    def save(self, user_id, conversation_id, state, *, final_public_plan=False):
        from contextlib import closing
        from .task_context import bind_task_owners
        from agent.run_context import checkpoint_current_run
        from .state_version import StateSnapshot, StateConflict
        from .task_context import TaskScopeError
        from agent.run_context import current_run, RunScopeError
        if type(final_public_plan) is not bool:
            raise TypeError('final public plan marker must be boolean')
        checkpoint_current_run(user_id, conversation_id)
        guarded = isinstance(state, StateSnapshot)
        if guarded and state._store_scope != self._scope(user_id, conversation_id):
            raise TaskScopeError('snapshot belongs to another state scope')
        context = current_run()
        if final_public_plan and (not guarded or context is None or context.journal is None):
            raise RunScopeError('final public plan requires a guarded durable execution')
        bind_task_owners(state, user_id, conversation_id)
        payload = json.dumps(state, ensure_ascii=False)
        public_reference = None
        with closing(self._connect()) as conn:
            if guarded:
                revision = state.revision
                if type(revision) is not int or revision < 0:
                    raise ValueError('invalid state revision')
                if state._exists:
                    cursor = conn.execute('UPDATE dialogue_state SET state=?,updated_at=CURRENT_TIMESTAMP,revision=revision+1 WHERE user_id=? AND conversation_id=? AND revision=?',
                                          (payload, user_id, conversation_id, revision))
                else:
                    cursor = conn.execute('INSERT INTO dialogue_state(user_id,conversation_id,state,revision) VALUES(?,?,?,1) ON CONFLICT(user_id,conversation_id) DO NOTHING',
                                          (user_id, conversation_id, payload))
                if cursor.rowcount != 1:
                    raise StateConflict()
            else:
                conn.execute('INSERT INTO dialogue_state(user_id,conversation_id,state,revision) VALUES(?,?,?,1) ON CONFLICT(user_id,conversation_id) DO UPDATE SET state=excluded.state,updated_at=CURRENT_TIMESTAMP,revision=dialogue_state.revision+1',
                             (user_id, conversation_id, payload))
            from agent.run_context import current_run
            context = current_run()
            if context is not None and context.journal is not None:
                next_revision = conn.execute('SELECT revision FROM dialogue_state WHERE user_id=? AND conversation_id=?',
                                             (user_id, conversation_id)).fetchone()[0]
                context.journal.record_state_commit(conn, path=self.path, run_id=context.run_id,
                    user_id=user_id, conversation_id=conversation_id, revision=next_revision, guarded=guarded)
                if final_public_plan:
                    context.journal.record_public_plan(conn, path=self.path, run_id=context.run_id,
                        user_id=user_id, conversation_id=conversation_id, revision=next_revision, guarded=guarded)
                    from agent.travel.public_plan_reference import reference_from_snapshot
                    from agent.run_journal import RunJournalUnavailable
                    try:
                        columns = ('snapshot_id','run_id','task_id','task_version','state_revision','payload_sha256')
                        row = conn.execute('SELECT '+','.join(columns)+' FROM agent_public_plan_snapshots WHERE run_id=?',
                                           (context.run_id,)).fetchone()
                        if row is None:
                            raise ValueError('missing final public snapshot')
                        public_reference = reference_from_snapshot(dict(zip(columns,row)))
                    except (sqlite3.Error,ValueError,TypeError,KeyError):
                        raise RunJournalUnavailable() from None
                    context.checkpoint()
            conn.commit()
            if guarded:
                state._revision += 1
                state._exists = True
            return public_reference

    def load_for_update(self, user_id, conversation_id):
        from contextlib import closing
        from .state_version import StateSnapshot
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT state,revision FROM dialogue_state WHERE user_id=? AND conversation_id=?',
                               (user_id, conversation_id)).fetchone()
        return StateSnapshot(json.loads(row[0]) if row else {}, revision=row[1] if row else 0,
                             exists=row is not None, scope=self._scope(user_id, conversation_id))

    def latest_conversation_id(self, user_id):
        from contextlib import closing
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT conversation_id FROM dialogue_state WHERE user_id=? ORDER BY updated_at DESC, rowid DESC LIMIT 1', (user_id,)).fetchone()
            return row[0] if row else None


def advance_state(state, demand, text):
    from .task_context import advance_task_context
    state = deepcopy(state)
    knowledge_focus = (demand.domain == 'general' and demand.act == 'explain'
                       and demand.intent in ('knowledge_query', 'location_query')
                       and demand.rule != 'weather_explain')
    task_demand = demand
    if knowledge_focus and state.get('active_domain'):
        task_demand = deepcopy(demand)
        task_demand.relation = 'interrupt'
    state['task_envelopes'] = advance_task_context(state, task_demand, text)
    if demand.itinerary_change:
        state.pop('travel_retry', None)
        state['last_requests'] = {**state.get('last_requests', {}), 'travel': state['task_envelopes']['travel']['goal']}
    state['recent'] = (state.get('recent', []) + [{'role': 'user', 'content': text[:1000]}])[-6:]
    if demand.relation == 'resume':
        state['pending_tasks'] = [t for t in state.get('pending_tasks', []) if t['domain'] != demand.domain]
    if demand.act == 'cancel':
        state.update(active_domain='', expected_slot=None, pending_tasks=[], last_requests={})
        state.pop('energy_intake', None)
        state.pop('intake_paused', None)
        state.pop('report_context', None)
    elif demand.tasks:
        state['pending_tasks'] = demand.tasks
    elif demand.act in ('plan', 'update'):
        if demand.act == 'plan' and demand.domain == 'energy' and demand.relation != 'resume':
            state.pop('energy_intake', None)
            state.pop('intake_paused', None)
        if state.get('active_domain') != demand.domain:
            state['expected_slot'] = None
        state['active_domain'] = demand.domain
        if demand.domain != 'energy' and state.get('energy_intake'):
            state['intake_paused'] = True
        elif demand.domain == 'energy':
            # 回到节能任务(用户在答补数问卷):「暂停」只是"先答完插话",不是死掉。
            state.pop('intake_paused', None)
        if demand.act == 'plan' and demand.relation != 'resume' and demand.rule != 'itinerary_navigation':
            goal = ((state.get('task_envelopes') or {}).get('travel') or {}).get('goal') if demand.domain == 'travel' else None
            state['last_requests'] = {**state.get('last_requests', {}), demand.domain: goal or demand.message}
        state['pending_tasks'] = [t for t in state.get('pending_tasks', []) if t['domain'] != demand.domain]
    elif demand.relation in ('interrupt', 'switch') and state.get('energy_intake'):
        state['intake_paused'] = True
    if knowledge_focus:
        intake = state.get('travel_intake')
        pending_travel_intake = isinstance(intake, dict) and bool(intake.get('queue'))
        energy = state.get('energy_intake')
        pending_energy_intake = isinstance(energy, dict) and bool(energy.get('queue'))
        if pending_travel_intake:
            # 出行澄清还在等答案:别清空 active_domain,否则问卷变成孤儿,
            # 用户下一句回答接不上(2026-11-20 线上会话)。
            state['active_domain'] = 'travel'
        elif pending_energy_intake:
            # 节能补数问卷同理:插话之后还要能接着答。
            state['active_domain'] = 'energy'
        else:
            state.update(active_domain='', expected_slot=None)
    state['last_decision'] = asdict(demand)
    return state


def mode_is_shadow():
    return os.getenv("UNDERSTANDING_MODE", "hybrid").lower() == "shadow"
