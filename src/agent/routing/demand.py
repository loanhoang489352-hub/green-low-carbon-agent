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


def initialize_dialogue_wal():
    """One startup attempt before workers start. Never change mode per request."""
    import logging
    from contextlib import closing
    from paths import DATA_DIR
    try:
        with closing(sqlite3.connect(DATA_DIR / 'dialogue_state.db', timeout=5)) as conn:
            if conn.execute('PRAGMA journal_mode=WAL').fetchone()[0].lower() == 'wal':
                return True
    except sqlite3.Error:
        pass
    logging.getLogger(__name__).warning('Dialogue WAL unavailable, keeping existing journal mode')
    return False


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
        from .task_stack import bind_stack_owners
        bind_stack_owners(state, user_id, conversation_id)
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
            # Lock waits and transaction work also consume this turn's budget.
            # Check last so a stopped turn cannot publish a new task revision.
            if context is not None:
                context.budget.check_time()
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
    from .task_stack import cancel_task_frame, remember_focus, sync_task_stack, top_resumable_domain
    state = deepcopy(state)
    if demand.rule == 'continue_stream':
        # This delivery instruction is not a new topic, a form answer or a task
        # switch. The owning stream has already added the original user turn.
        state["last_decision"] = asdict(demand)
        return state
    prev_active = str(state.get("active_domain") or "")
    switching = demand.act in ("plan", "update") and prev_active != demand.domain
    remember_focus(state, switching=switching)
    state["recent"] = (state.get("recent", []) + [{"role": "user", "content": text[:1200]}])[-12:]
    state["last_decision"] = asdict(demand)
    if demand.act == "cancel":
        domain = demand.domain if demand.domain in ("energy", "travel") else top_resumable_domain(state)
        if domain:
            cancel_task_frame(state, domain)
        else:
            state.update(active_domain="", expected_slot=None, pending_tasks=[], last_requests={})
        return state

    task_demand = demand
    if prev_active and demand.domain == "general" and demand.act in ("explain", "advise", "greet"):
        task_demand = deepcopy(demand)
        task_demand.relation = "interrupt"
    state["task_envelopes"] = advance_task_context(state, task_demand, text)
    if demand.itinerary_change and demand.rule != "travel_route_confirm_action":
        state.pop("travel_retry", None)
        state["last_requests"] = {**state.get("last_requests", {}), "travel": state["task_envelopes"]["travel"]["goal"]}
    if demand.relation == 'resume':
        state['pending_tasks'] = [t for t in state.get('pending_tasks', []) if t['domain'] != demand.domain]
    if demand.tasks:
        state['pending_tasks'] = demand.tasks
    elif demand.act in ('plan', 'update'):
        if demand.act == 'plan' and demand.domain == 'energy' and demand.relation != 'resume':
            state.pop('energy_intake', None)
            state.pop('intake_paused', None)
            if (state.get('dialogue_act') or {}).get('domain') == 'energy':
                state.pop('dialogue_act', None)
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
    # A policy offer may invite a follow-up. Keep its separate focus without
    # dropping the resumable task, slot or retry binding saved on the frame.
    if (task_demand.domain == "general" and task_demand.intent == "knowledge_query"
            and any(word in text for word in ("政策", "补贴", "碳普惠", "环保规定"))
            and not (state.get(prev_active + "_intake") or {}).get("queue")):
        state.update(active_domain="", expected_slot=None)
    if demand.act in ("plan", "update") and demand.domain == "travel":
        travel = state["task_envelopes"].get("travel") or {}
        retry = state.get("travel_retry") or {}
        if retry and (retry.get("task_id") != travel.get("task_id")
                      or retry.get("task_version") != travel.get("version")):
            state.pop("travel_retry", None)
    sync_task_stack(state, task_demand, text, prev_active=prev_active)
    return state


def mode_is_shadow():
    return os.getenv("UNDERSTANDING_MODE", "hybrid").lower() == "shadow"
