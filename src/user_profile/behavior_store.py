"""Private, explicit behavioral observations. No chat mining or ranking writes."""
import json
from pathlib import Path
import sqlite3
import time
from agent.behavior import project_behavior, KINDS, STAGES, SHIFT


class BehaviorConflict(ValueError):
    pass


class BehaviorStore:
    def __init__(self, path=None, policy_path=None):
        from paths import DATA_DIR, CONFIG_DIR
        self.path = Path(path or DATA_DIR / 'behavior_events.db')
        self.policy_path = Path(policy_path or CONFIG_DIR / 'behavior_support.json')

    def _policy(self):
        policy = json.loads(self.policy_path.read_text(encoding='utf-8'))
        if policy != {'version': 'B1-20261115', 'mode': 'shadow', 'target': 'eligible_opportunity_completion',
                      'source': 'user_report', 'alpha': 1.0, 'beta': 1.0}:
            raise ValueError('Behavior policy is not the approved B1 shadow configuration')
        return policy

    @staticmethod
    def _scope(owner, behavior_key, scope):
        for v in (owner, behavior_key, scope):
            if not isinstance(v, str) or not 1 <= len(v.strip()) <= 128 or any(ord(c) < 32 for c in v):
                raise ValueError('Explicit owner, behavior and observation window required')

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute('CREATE TABLE IF NOT EXISTS behavior_events (owner TEXT NOT NULL, event_id TEXT NOT NULL, behavior_key TEXT NOT NULL, scope TEXT NOT NULL, payload TEXT NOT NULL, observed_at REAL NOT NULL, PRIMARY KEY(owner,event_id))')
        conn.commit()
        return conn

    @staticmethod
    def _rows(conn, owner, behavior_key, scope):
        rows = conn.execute('SELECT payload FROM behavior_events WHERE owner=? AND behavior_key=? AND scope=? ORDER BY rowid LIMIT 2001', (owner, behavior_key, scope)).fetchall()
        if len(rows) > 2000:
            raise ValueError('Observation window exceeds event limit')
        return [json.loads(row['payload']) for row in rows]

    def state(self, owner, behavior_key, scope):
        self._scope(owner, behavior_key, scope)
        events = []
        if self.path.exists():
            conn = sqlite3.connect(f'{self.path.resolve().as_uri()}?mode=ro', uri=True, timeout=5)
            conn.row_factory = sqlite3.Row
            try:
                events = self._rows(conn, owner, behavior_key, scope)
            finally:
                conn.close()
        return self._view(events, behavior_key, scope)

    def _view(self, events, behavior_key, scope):
        projection = project_behavior(events, behavior_key, scope, self._policy())
        return {'state': projection, 'mode': 'shadow', 'policy_version': 'B1-20261115',
                'events': [{k: e.get(k) for k in ('event_id','kind','value','opportunity_id','supersedes')} for e in events[-100:]],
                'notice': '仅为用户自报的条件完成估计，不是工具核验结果或干预因果效果；不影响推荐排序。'}

    def append(self, owner, supplied):
        if not isinstance(supplied, dict) or supplied.get('consent') is not True:
            raise ValueError('Explicit voluntary submission required')
        if supplied.get('source', 'user_report') != 'user_report':
            raise ValueError('Self reports cannot claim tool verification')
        fields = ('event_id','behavior_key','scope','kind','value','opportunity_id','supersedes')
        event = {k: supplied[k] for k in fields if k in supplied}
        self._scope(owner, event.get('behavior_key'), event.get('scope'))
        if not isinstance(event.get('kind'), str) or event['kind'] not in KINDS - {'feasibility'}:
            raise ValueError('Invalid event kind')
        for name in ('event_id','opportunity_id','supersedes'):
            if name in event and (not isinstance(event[name], str) or not 1 <= len(event[name]) <= 128):
                raise ValueError('Invalid event reference')
        if 'event_id' not in event:
            raise ValueError('Stable event_id required')
        if event['kind'] == 'outcome' and type(event.get('value')) is not bool:
            raise ValueError('Outcome must explicitly be completed or not completed')
        if event['kind'] == 'withdrawal' and event.get('value') is not None:
            raise ValueError('Withdrawal contains a reference, not arbitrary content')
        if event['kind'] not in ('outcome','withdrawal') and (not isinstance(event.get('value'), str) or not 1 <= len(event['value']) <= 500):
            raise ValueError('Explicit observation text required (1-500 chars)')
        enums = {'stage': STAGES, 'explanation_preference': {'brief','detailed','layered'}, 'support_preference': SHIFT}
        if event['kind'] in enums and event.get('value') not in enums[event['kind']]:
            raise ValueError('Invalid explicit observation choice')
        event.update(source='user_report', confirmed=True)
        payload = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        conn = self._connect()
        try:
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute('SELECT payload FROM behavior_events WHERE owner=? AND event_id=?', (owner,event['event_id'])).fetchone()
            if existing and existing['payload'] != payload:
                raise BehaviorConflict('Event identity already used for different content')
            events = self._rows(conn, owner,event['behavior_key'],event['scope'])
            if not existing:
                if len(events) >= 2000:
                    raise ValueError('Observation window event limit reached')
                events.append(event)
            view = self._view(events,event['behavior_key'],event['scope'])
            if not existing:
                conn.execute('INSERT INTO behavior_events VALUES(?,?,?,?,?,?)',(owner,event['event_id'],event['behavior_key'],event['scope'],payload,time.time()))
            conn.commit()
            return {**view,'receipt':{'event_id':event['event_id'],'created':not bool(existing),'saved':True}}
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
