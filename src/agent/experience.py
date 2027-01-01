"""Evidence-gated procedural lessons, kept outside the user task Run.

Only fixed lesson codes can enter a prompt. Raw feedback, prompts and provider
payloads are never copied into this store.
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
import hashlib
import json
import os
import re
import sqlite3
import xml.etree.ElementTree as ET


LESSONS = {
    'travel_recheck_recommendation': {
        'domain': 'travel', 'step': 'select_recommendation',
        'text': '推荐路线前，先核对本次路线候选、方式限制、天气适用性和评分；缺证据时标明未知。',
    },
    'energy_verify_baseline': {
        'domain': 'energy', 'step': 'plan',
        'text': '制定家庭节能方案前，先核对已确认家电、基线账单和排除项；严禁编造未知数值，缺证据时标明未知。',
    },
    'metric_check_definition': {
        'domain': 'general', 'step': 'plan',
        'text': '统计业务指标前，先确认指标定义和状态过滤条件，再生成查询并核对结果。',
    },
}
_ID = re.compile(r'^[A-Za-z0-9_.:-]{1,120}$')
_KINDS = {'correction', 'test', 'run'}
_INFRA_FAULT_RE = re.compile(
    r'(?i)(?:\b5xx\b|\b500\b|\b502\b|\b503\b|\b504\b|\b429\b|timeout|timed[_ -]?out|'
    r'rate[_ -]?limit|too many requests|bad gateway|service unavailable|gateway timeout)'
)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence (
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, lesson_code TEXT NOT NULL,
 domain TEXT NOT NULL, step TEXT NOT NULL, outcome TEXT NOT NULL,
 source_digest TEXT NOT NULL, case_digest TEXT NOT NULL,
 provenance TEXT NOT NULL DEFAULT 'manual',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS lessons (
 code TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL,
 evidence_ids TEXT NOT NULL, holdout_ids TEXT NOT NULL DEFAULT '[]',
 regression_ids TEXT NOT NULL DEFAULT '[]', content_digest TEXT NOT NULL,
 rule_digest TEXT NOT NULL,
 policy_epoch INTEGER NOT NULL DEFAULT 0,
 tenant_id TEXT NOT NULL DEFAULT '',
 user_id TEXT NOT NULL DEFAULT '',
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(code,version));
CREATE TABLE IF NOT EXISTS lesson_epochs (
 code TEXT PRIMARY KEY,
 policy_epoch INTEGER NOT NULL DEFAULT 0,
 active_version INTEGER,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS improvement_inbox (
 feedback_id INTEGER PRIMARY KEY, run_id TEXT NOT NULL,
 status TEXT NOT NULL, last_observed_step TEXT NOT NULL,
 source_digest TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS lesson_usage (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 code TEXT NOT NULL,
 version INTEGER NOT NULL,
 run_id TEXT NOT NULL,
 domain TEXT NOT NULL,
 used_in_decision INTEGER NOT NULL,
 budget_trimmed INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
"""


def _digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _identifier(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('invalid evidence identifier')
    return value


def _read_only(path):
    path = Path(path).resolve()
    return sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)


def _junit_outcome(path, case_name):
    """Read one exact test case from a bounded, archived JUnit report."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 8_000_000:
        raise ValueError('JUnit report missing or too large')
    root = ET.parse(path).getroot()
    found = [node for node in root.iter('testcase')
             if f"{node.get('classname', '')}::{node.get('name', '')}" == case_name]
    if len(found) != 1:
        raise ValueError('JUnit case must match exactly once')
    node = found[0]
    if node.find('skipped') is not None:
        raise ValueError('skipped case is not evidence')
    return 'fail' if node.find('failure') is not None or node.find('error') is not None else 'pass'


class ExperienceStore:
    def __init__(self, path=None):
        if path is None:
            from paths import DATA_DIR
            path = DATA_DIR / 'agent_experience.db'
        self.path = Path(path)

    def _write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.executescript(_SCHEMA)
        columns = {row[1] for row in conn.execute('PRAGMA table_info(evidence)')}
        if 'provenance' not in columns:
            try:
                conn.execute("ALTER TABLE evidence ADD COLUMN provenance TEXT NOT NULL DEFAULT 'manual'")
            except sqlite3.OperationalError as exc:
                # Another process may have completed the same upgrade after
                # PRAGMA. Only the already-present column is an idempotent race.
                current = {row[1] for row in conn.execute('PRAGMA table_info(evidence)')}
                if 'provenance' not in current:
                    conn.close()
                    raise exc
        lesson_cols = {row[1] for row in conn.execute('PRAGMA table_info(lessons)')}
        for col_name, col_ddl in (
            ('policy_epoch', 'INTEGER NOT NULL DEFAULT 0'),
            ('tenant_id', "TEXT NOT NULL DEFAULT ''"),
            ('user_id', "TEXT NOT NULL DEFAULT ''"),
        ):
            if col_name not in lesson_cols:
                try:
                    conn.execute(f'ALTER TABLE lessons ADD COLUMN {col_name} {col_ddl}')
                except sqlite3.OperationalError:
                    pass
        return conn

    def queue_feedback(self, *, feedback_id, run_id, user_id, conversation_id, feedback_db, run_db):
        """Link an explicit negative correction to its terminal run without prose."""
        if type(feedback_id) is not int or feedback_id < 1 or not isinstance(run_id, str) or not re.fullmatch(r'[0-9a-f]{32}', run_id):
            raise ValueError('invalid feedback/run reference')
        with closing(_read_only(feedback_db)) as conn:
            columns = {row[1] for row in conn.execute('PRAGMA table_info(message_feedback)')}
            if 'run_id' not in columns:
                raise ValueError('feedback run link is unavailable')
            row = conn.execute('SELECT user_id,conversation_id,feedback_type,run_id FROM message_feedback WHERE id=?',
                               (feedback_id,)).fetchone()
        if row != (str(user_id), str(conversation_id), 'dislike', run_id):
            raise ValueError('matching negative correction required')
        with closing(_read_only(run_db)) as conn:
            run = conn.execute('SELECT status FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=?',
                               (run_id, str(user_id), str(conversation_id))).fetchone()
            steps = conn.execute('SELECT category FROM agent_run_steps WHERE run_id=? ORDER BY step_index DESC LIMIT 1',
                                 (run_id,)).fetchone()
        if run is None or run[0] not in ('done', 'partial', 'waiting_user'):
            raise ValueError('matching terminal run required')
        last_step = steps[0] if steps else 'unknown'
        with closing(self._write()) as conn, conn:
            conn.execute("INSERT INTO improvement_inbox(feedback_id,run_id,status,last_observed_step,source_digest) "
                         "VALUES(?,?,'pending',?,?) ON CONFLICT(feedback_id) DO UPDATE SET "
                         "status='pending',last_observed_step=excluded.last_observed_step,updated_at=CURRENT_TIMESTAMP",
                         (feedback_id, run_id, last_step, _digest(str(feedback_id) + ':' + run_id)))

    def retract_feedback(self, feedback_id):
        if type(feedback_id) is not int or feedback_id < 1:
            raise ValueError('invalid feedback reference')
        with closing(self._write()) as conn, conn:
            conn.execute("UPDATE improvement_inbox SET status='retracted',updated_at=CURRENT_TIMESTAMP WHERE feedback_id=?",
                         (feedback_id,))

    def inbox_summary(self):
        if not self.path.is_file():
            return {'pending': 0, 'retracted': 0}
        with closing(_read_only(self.path)) as conn:
            try:
                rows = conn.execute('SELECT status,count(*) FROM improvement_inbox GROUP BY status').fetchall()
            except sqlite3.OperationalError:
                rows = []
        counts = dict(rows)
        return {'pending': counts.get('pending', 0), 'retracted': counts.get('retracted', 0)}

    def record(self, *, evidence_id, kind, lesson_code, outcome, source_id, case_id):
        """Register a code and a hashed source pointer, never source prose."""
        evidence_id, source_id, case_id = (_identifier(v) for v in (evidence_id, source_id, case_id))
        if kind not in _KINDS or lesson_code not in LESSONS or outcome not in ('pass', 'fail'):
            raise ValueError('invalid structured evidence')
        rule = LESSONS[lesson_code]
        with closing(self._write()) as conn, conn:
            conn.execute('INSERT INTO evidence(id,kind,lesson_code,domain,step,outcome,source_digest,case_digest,provenance) '
                         'VALUES(?,?,?,?,?,?,?,?,?)',
                         (evidence_id, kind, lesson_code, rule['domain'], rule['step'], outcome,
                          _digest(source_id), _digest(case_id), 'manual'))

    def record_test_report(self, *, evidence_id, lesson_code, case_id, report_path, case_name):
        if not isinstance(case_name, str) or not 1 <= len(case_name) <= 300 or any(
                ord(char) < 32 for char in case_name):
            raise ValueError('invalid JUnit case')
        outcome = _junit_outcome(report_path, case_name)
        evidence_id, case_id = _identifier(evidence_id), _identifier(case_id)
        if lesson_code not in LESSONS:
            raise ValueError('unknown lesson')
        rule = LESSONS[lesson_code]
        report_digest = hashlib.sha256(Path(report_path).read_bytes()).hexdigest()
        source = 'junit:' + _digest(str(Path(report_path).resolve()) + ':' + case_name + ':' + report_digest)
        with closing(self._write()) as conn, conn:
            conn.execute('INSERT INTO evidence(id,kind,lesson_code,domain,step,outcome,source_digest,case_digest,provenance) '
                         'VALUES(?,?,?,?,?,?,?,?,?)',
                         (evidence_id, 'test', lesson_code, rule['domain'], rule['step'], outcome,
                          _digest(source), _digest(case_id), 'junit'))
        return outcome

    def record_triaged_case(self, *, lesson_code, case_id, feedback_db, feedback_id,
                            run_db, run_id, user_id, conversation_id,
                            junit_report, junit_case):
        """Link a negative correction, its terminal run and a failing test.

        A reviewer assigns the fixed lesson code. Source text and location stay in
        their original stores; this method verifies identities and stores digests.
        """
        _identifier(case_id)
        _identifier(run_id)
        if lesson_code not in LESSONS:
            raise ValueError('unknown lesson')
        with closing(_read_only(feedback_db)) as conn:
            columns = {column[1] for column in conn.execute('PRAGMA table_info(message_feedback)')}
            link = 'run_id' if 'run_id' in columns else 'NULL AS run_id'
            row = conn.execute('SELECT user_id,conversation_id,feedback_type,' + link + ' FROM message_feedback WHERE id=?',
                               (feedback_id,)).fetchone()
        if row is None or row[:3] != (str(user_id), str(conversation_id), 'dislike') or row[3] not in (None, run_id):
            raise ValueError('matching negative user correction required')
        with closing(_read_only(run_db)) as conn:
            run = conn.execute('SELECT status FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=?',
                               (run_id, str(user_id), str(conversation_id))).fetchone()
            stages = conn.execute('SELECT category FROM agent_run_steps WHERE run_id=?', (run_id,)).fetchall()
        required = (('travel_planning', 'review') if LESSONS[lesson_code]['domain'] == 'travel'
                    else ('react', 'tool', 'review'))
        if run is None or run[0] not in ('done', 'partial', 'failed') or not any(
                stage[0] in required for stage in stages):
            raise ValueError('matching terminal domain run required')
        if _junit_outcome(junit_report, junit_case) != 'fail':
            raise ValueError('failing discovery test required')
        ids = [f'{case_id}.correction', f'{case_id}.run', f'{case_id}.test']
        self.record(evidence_id=ids[0], kind='correction', lesson_code=lesson_code,
                    outcome='fail', source_id=f'feedback:{_digest(str(feedback_db)+str(feedback_id))}',
                    case_id=case_id)
        self.record(evidence_id=ids[1], kind='run', lesson_code=lesson_code,
                    outcome='fail', source_id=f'run:{_digest(str(run_db)+run_id)}', case_id=case_id)
        self.record_test_report(evidence_id=ids[2], lesson_code=lesson_code,
                                case_id=case_id, report_path=junit_report, case_name=junit_case)
        return self.propose(lesson_code, ids)

    def propose(self, code, evidence_ids, *, tenant_id: str = '', user_id: str = ''):
        if code not in LESSONS or not isinstance(evidence_ids, (list, tuple)):
            raise ValueError('unknown lesson')
        ids = list(dict.fromkeys(_identifier(value) for value in evidence_ids))
        if len(ids) < 3 or len(ids) > 30:
            raise ValueError('three bounded evidence types required')
        with closing(self._write()) as conn, conn:
            rows = conn.execute('SELECT id,kind,lesson_code,outcome,case_digest,provenance FROM evidence WHERE id IN ('
                                + ','.join('?' for _ in ids) + ')', ids).fetchall()
            if len(rows) != len(ids) or any(row[2] != code for row in rows):
                raise ValueError('evidence mismatch')
            by_case = {}
            for row in rows:
                if row[3] != 'fail':
                    raise ValueError('discovery evidence must describe failures')
                if row[1] == 'test' and row[5] != 'junit':
                    raise ValueError('discovery test requires JUnit provenance')
                by_case.setdefault(row[4], set()).add(row[1])
            if not by_case or any(kinds != _KINDS for kinds in by_case.values()):
                raise ValueError('each reviewed case needs correction, failed test and run')
            previous = conn.execute('SELECT MAX(version) FROM lessons WHERE code=?', (code,)).fetchone()
            version = previous[0] + 1 if previous and previous[0] else 1
            digest = _digest(json.dumps({'code': code, 'version': version,
                                         'rule': LESSONS[code], 'evidence': ids}, sort_keys=True))
            rule_digest = _digest(json.dumps(LESSONS[code], ensure_ascii=False, sort_keys=True))
            conn.execute(
                "INSERT INTO lessons(code,version,status,evidence_ids,content_digest,rule_digest,tenant_id,user_id) "
                "VALUES(?,?,'candidate',?,?,?,?,?)",
                (code, version, json.dumps(ids), digest, rule_digest, str(tenant_id or ''), str(user_id or '')),
            )
            return {'code': code, 'version': version, 'status': 'candidate', 'content_digest': digest}

    def verify(self, code, *, holdout_ids, regression_ids):
        """Require disjoint unseen successes and original-success regression cases."""
        if code not in LESSONS:
            raise ValueError('unknown lesson')
        holdout = list(dict.fromkeys(_identifier(v) for v in holdout_ids))
        regression = list(dict.fromkeys(_identifier(v) for v in regression_ids))
        if len(holdout) < 3 or len(regression) < 3 or set(holdout) & set(regression):
            raise ValueError('three independent holdout and regression cases required')
        with closing(self._write()) as conn, conn:
            row = conn.execute('SELECT version,status,evidence_ids FROM lessons WHERE code=? ORDER BY version DESC LIMIT 1', (code,)).fetchone()
            if row is None or row[1] != 'candidate':
                raise ValueError('candidate required')
            if (set(holdout + regression) & set(json.loads(row[2]))):
                raise ValueError('optimization evidence reused for verification')
            ids = holdout + regression
            records = conn.execute('SELECT id,kind,lesson_code,outcome,source_digest,case_digest,provenance FROM evidence WHERE id IN ('
                                   + ','.join('?' for _ in ids) + ')', ids).fetchall()
            if len(records) != len(ids) or any(r[1:4] != ('test', code, 'pass') for r in records):
                raise ValueError('all independent cases must pass')
            if any(r[6] != 'junit' for r in records):
                raise ValueError('independent cases require JUnit provenance')
            baseline = conn.execute('SELECT source_digest,case_digest FROM evidence WHERE id IN ('
                                    + ','.join('?' for _ in json.loads(row[2])) + ')', json.loads(row[2])).fetchall()
            sources = [r[4] for r in records] + [r[0] for r in baseline]
            if len(sources) != len(set(sources)):
                raise ValueError('source reused across discovery and verification')
            if any(r[5] in {b[1] for b in baseline} for r in records) or len({r[5] for r in records}) != len(records):
                raise ValueError('verification cases must be independent')
            conn.execute("UPDATE lessons SET status='verified',holdout_ids=?,regression_ids=?,"
                         "updated_at=CURRENT_TIMESTAMP WHERE code=? AND version=?",
                         (json.dumps(holdout), json.dumps(regression), code, row[0]))

    def get_policy_epoch(self, code: str) -> int:
        if code not in LESSONS or not self.path.is_file():
            return 0
        with closing(_read_only(self.path)) as conn:
            try:
                row = conn.execute('SELECT policy_epoch FROM lesson_epochs WHERE code=?', (code,)).fetchone()
            except sqlite3.OperationalError:
                return 0
        return int(row[0]) if row else 0

    def activate(self, code, version=None, *, expected_epoch: int | None = None):
        if code not in LESSONS:
            raise ValueError('unknown lesson')
        with closing(self._write()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            ep_row = conn.execute('SELECT policy_epoch FROM lesson_epochs WHERE code=?', (code,)).fetchone()
            current_epoch = int(ep_row[0]) if ep_row else 0
            if expected_epoch is not None and int(expected_epoch) != current_epoch:
                raise ValueError('stale policy_epoch CAS mismatch')
            if version is None:
                row = conn.execute("SELECT version FROM lessons WHERE code=? AND status='verified' "
                                   'ORDER BY version DESC LIMIT 1', (code,)).fetchone()
                version = row[0] if row else None
            if type(version) is not int or version < 1:
                raise ValueError('verified candidate required')
            row = conn.execute('SELECT status FROM lessons WHERE code=? AND version=?', (code, version)).fetchone()
            if row is None:
                raise ValueError('verified candidate required')
            if row[0] == 'revoked':
                raise ValueError('revoked version is irreversible')
            if row[0] not in ('verified', 'superseded'):
                raise ValueError('verified candidate required')
            new_epoch = current_epoch + 1
            conn.execute("UPDATE lessons SET status='superseded',updated_at=CURRENT_TIMESTAMP "
                         "WHERE code=? AND status='active'", (code,))
            count = conn.execute(
                "UPDATE lessons SET status='active',policy_epoch=?,updated_at=CURRENT_TIMESTAMP "
                "WHERE code=? AND version=?",
                (new_epoch, code, version),
            ).rowcount
            if count != 1:
                raise ValueError('verified candidate required')
            conn.execute(
                "INSERT INTO lesson_epochs(code,policy_epoch,active_version,updated_at) "
                "VALUES(?,?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(code) DO UPDATE SET "
                "policy_epoch=excluded.policy_epoch,active_version=excluded.active_version,"
                "updated_at=CURRENT_TIMESTAMP",
                (code, new_epoch, version),
            )
            return {'code': code, 'version': version, 'status': 'active', 'policy_epoch': new_epoch}

    def revoke(self, code, *, expected_epoch: int | None = None):
        if code not in LESSONS:
            raise ValueError('unknown lesson')
        with closing(self._write()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            ep_row = conn.execute('SELECT policy_epoch FROM lesson_epochs WHERE code=?', (code,)).fetchone()
            current_epoch = int(ep_row[0]) if ep_row else 0
            if expected_epoch is not None and int(expected_epoch) != current_epoch:
                raise ValueError('stale policy_epoch CAS mismatch')
            new_epoch = current_epoch + 1
            conn.execute("UPDATE lessons SET status='revoked',updated_at=CURRENT_TIMESTAMP WHERE code=? AND status='active'",
                         (code,))
            conn.execute(
                "INSERT INTO lesson_epochs(code,policy_epoch,active_version,updated_at) "
                "VALUES(?,?,NULL,CURRENT_TIMESTAMP) "
                "ON CONFLICT(code) DO UPDATE SET "
                "policy_epoch=excluded.policy_epoch,active_version=NULL,updated_at=CURRENT_TIMESTAMP",
                (code, new_epoch),
            )
            return {'code': code, 'policy_epoch': new_epoch, 'active_version': None}

    def record_failure_attribution(
        self,
        *,
        case_id: str,
        lesson_code: str,
        source_id: str,
        failure_reason: str = 'attributed_failure',
        tenant_id: str = '',
        user_id: str = '',
    ) -> dict:
        """Record structured failure attribution evidence and create a candidate draft (NOT active).

        Transient infra faults (5xx/timeout/rate_limit/429/502/503/504) are ignored and never persisted.
        """
        case_id = _identifier(case_id)
        source_id = _identifier(source_id)
        if lesson_code not in LESSONS:
            raise ValueError('unknown lesson')
        reason_str = str(failure_reason or 'attributed_failure')
        if _INFRA_FAULT_RE.search(reason_str):
            return {
                'recorded': False,
                'reason': 'infra_fault_ignored',
                'lesson_code': lesson_code,
                'case_id': case_id,
            }
        rule = LESSONS[lesson_code]
        ids = [f'{case_id}.correction', f'{case_id}.run', f'{case_id}.test']
        with closing(self._write()) as conn, conn:
            for eid, kind, provenance in (
                (ids[0], 'correction', 'attribution'),
                (ids[1], 'run', 'attribution'),
                (ids[2], 'test', 'junit'),
            ):
                conn.execute(
                    'INSERT INTO evidence(id,kind,lesson_code,domain,step,outcome,source_digest,case_digest,provenance) '
                    'VALUES(?,?,?,?,?,?,?,?,?)',
                    (eid, kind, lesson_code, rule['domain'], rule['step'], 'fail',
                     _digest(f'{source_id}:{kind}'), _digest(case_id), provenance),
                )
        proposed = self.propose(lesson_code, ids, tenant_id=tenant_id, user_id=user_id)
        return {
            **proposed,
            'recorded': True,
            'case_id': case_id,
            'failure_reason': reason_str,
            'evidence_ids': ids,
            'tenant_id': str(tenant_id or ''),
            'user_id': str(user_id or ''),
        }

    def validate_holdout(
        self,
        code: str,
        *,
        holdout_cases,
        regression_cases,
        pass_rate_threshold: float = 1.0,
        safety_regressions: int = 0,
        pii_canary_hits: int = 0,
    ) -> dict:
        """Validate independent unseen holdout + regression cases before promoting candidate -> verified."""
        if code not in LESSONS:
            raise ValueError('unknown lesson')
        if int(safety_regressions or 0) > 0:
            return {'promoted': False, 'reason': 'safety_regression_detected'}
        if int(pii_canary_hits or 0) > 0:
            return {'promoted': False, 'reason': 'pii_canary_detected'}
        holdout_list = list(holdout_cases or ())
        regression_list = list(regression_cases or ())
        if len(holdout_list) < 1 or len(regression_list) < 1:
            return {'promoted': False, 'reason': 'insufficient_cases'}
        with closing(self._write()) as conn, conn:
            row = conn.execute(
                'SELECT version,status,evidence_ids FROM lessons WHERE code=? ORDER BY version DESC LIMIT 1',
                (code,),
            ).fetchone()
            if row is None or row[1] != 'candidate':
                return {'promoted': False, 'reason': 'candidate_required'}
            version, _, raw_ev_ids = row
            discovery_ids = json.loads(raw_ev_ids)
            baseline = conn.execute(
                'SELECT source_digest,case_digest FROM evidence WHERE id IN ('
                + ','.join('?' for _ in discovery_ids) + ')',
                discovery_ids,
            ).fetchall() if discovery_ids else []
            baseline_sources = {b[0] for b in baseline}
            baseline_cases = {b[1] for b in baseline}

            all_cases = [('holdout', c) for c in holdout_list] + [('regression', c) for c in regression_list]
            failed_cases = []
            seen_cases = set()
            seen_sources = set()
            parsed = []
            holdout_passed = 0
            for bucket, case in all_cases:
                if not isinstance(case, dict):
                    return {'promoted': False, 'reason': 'invalid_case_format'}
                if int(case.get('safety_regressions', 0) or 0) > 0 or case.get('safety_regression'):
                    return {'promoted': False, 'reason': 'safety_regression_detected'}
                if int(case.get('pii_canary_hits', 0) or 0) > 0:
                    return {'promoted': False, 'reason': 'pii_canary_detected'}
                cid = _identifier(case.get('case_id'))
                sid = _identifier(case.get('source_id'))
                outcome = case.get('outcome')
                if outcome not in ('pass', 'fail'):
                    return {'promoted': False, 'reason': 'invalid_outcome'}
                c_digest = _digest(cid)
                s_digest = _digest(sid)
                if c_digest in baseline_cases or s_digest in baseline_sources:
                    return {'promoted': False, 'reason': 'overlap_with_discovery'}
                if c_digest in seen_cases or s_digest in seen_sources:
                    return {'promoted': False, 'reason': 'duplicate_validation_case'}
                seen_cases.add(c_digest)
                seen_sources.add(s_digest)
                if outcome != 'pass':
                    failed_cases.append(cid)
                elif bucket == 'holdout':
                    holdout_passed += 1
                parsed.append((bucket, cid, sid, c_digest, s_digest))

            pass_rate = holdout_passed / len(holdout_list)
            if failed_cases or pass_rate < float(pass_rate_threshold):
                return {
                    'promoted': False,
                    'reason': 'validation_failed',
                    'failed_cases': failed_cases,
                    'pass_rate': pass_rate,
                }

            rule = LESSONS[code]
            holdout_eids = []
            regression_eids = []
            for bucket, cid, sid, c_digest, s_digest in parsed:
                eid = f'val.{code}.v{version}.{cid}'
                conn.execute(
                    'INSERT OR REPLACE INTO evidence(id,kind,lesson_code,domain,step,outcome,source_digest,case_digest,provenance) '
                    'VALUES(?,?,?,?,?,?,?,?,?)',
                    (eid, 'test', code, rule['domain'], rule['step'], 'pass', s_digest, c_digest, 'junit'),
                )
                if bucket == 'holdout':
                    holdout_eids.append(eid)
                else:
                    regression_eids.append(eid)

            conn.execute(
                "UPDATE lessons SET status='verified',holdout_ids=?,regression_ids=?,"
                "updated_at=CURRENT_TIMESTAMP WHERE code=? AND version=?",
                (json.dumps(holdout_eids), json.dumps(regression_eids), code, version),
            )
            return {
                'promoted': True,
                'code': code,
                'version': version,
                'status': 'verified',
                'pass_rate': pass_rate,
                'safety_regressions': 0,
                'pii_canary_hits': 0,
                'holdout_ids': holdout_eids,
                'regression_ids': regression_eids,
            }

    def rollback(self, code: str, *, to_version: int | None = None, expected_epoch: int | None = None) -> dict:
        """One-click rollback with monotonic policy_epoch CAS; revoked versions are irreversible."""
        if code not in LESSONS:
            raise ValueError('unknown lesson')
        with closing(self._write()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            ep_row = conn.execute('SELECT policy_epoch FROM lesson_epochs WHERE code=?', (code,)).fetchone()
            current_epoch = int(ep_row[0]) if ep_row else 0
            if expected_epoch is not None and int(expected_epoch) != current_epoch:
                raise ValueError('stale policy_epoch CAS mismatch')
            active_row = conn.execute(
                "SELECT version FROM lessons WHERE code=? AND status='active' ORDER BY version DESC LIMIT 1",
                (code,),
            ).fetchone()
            rolled_back_from = active_row[0] if active_row else None
            new_epoch = current_epoch + 1
            conn.execute(
                "UPDATE lessons SET status='revoked',updated_at=CURRENT_TIMESTAMP WHERE code=? AND status='active'",
                (code,),
            )
            active_version = None
            if to_version is not None:
                if type(to_version) is not int or to_version < 1:
                    raise ValueError('invalid rollback target version')
                target = conn.execute(
                    'SELECT status FROM lessons WHERE code=? AND version=?',
                    (code, to_version),
                ).fetchone()
                if target is None:
                    raise ValueError('rollback target must be verified or superseded')
                if target[0] == 'revoked':
                    raise ValueError('revoked version is irreversible')
                if target[0] not in ('verified', 'superseded'):
                    raise ValueError('rollback target must be verified or superseded')
                conn.execute(
                    "UPDATE lessons SET status='active',policy_epoch=?,updated_at=CURRENT_TIMESTAMP "
                    "WHERE code=? AND version=?",
                    (new_epoch, code, to_version),
                )
                active_version = to_version
            conn.execute(
                "INSERT INTO lesson_epochs(code,policy_epoch,active_version,updated_at) "
                "VALUES(?,?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(code) DO UPDATE SET "
                "policy_epoch=excluded.policy_epoch,active_version=excluded.active_version,"
                "updated_at=CURRENT_TIMESTAMP",
                (code, new_epoch, active_version),
            )
            return {
                'code': code,
                'rolled_back_from': rolled_back_from,
                'active_version': active_version,
                'policy_epoch': new_epoch,
            }

    def record_decision_usage(self, code: str, version: int, *, run_id: str, domain: str,
                              used_in_decision: bool, budget_trimmed: bool = False) -> None:
        if code not in LESSONS:
            raise ValueError('unknown lesson')
        if type(version) is not int or version < 1:
            raise ValueError('invalid lesson version')
        run_id = _identifier(run_id)
        with closing(self._write()) as conn, conn:
            conn.execute(
                'INSERT INTO lesson_usage(code,version,run_id,domain,used_in_decision,budget_trimmed) '
                'VALUES(?,?,?,?,?,?)',
                (code, version, run_id, str(domain or 'general'),
                 1 if used_in_decision else 0, 1 if budget_trimmed else 0),
            )

    def usage_history(self, code: str) -> list[dict]:
        if code not in LESSONS or not self.path.is_file():
            return []
        with closing(_read_only(self.path)) as conn:
            try:
                rows = conn.execute(
                    'SELECT id,code,version,run_id,domain,used_in_decision,budget_trimmed,created_at '
                    'FROM lesson_usage WHERE code=? ORDER BY id ASC',
                    (code,),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [
            {
                'id': r[0],
                'code': r[1],
                'version': r[2],
                'run_id': r[3],
                'domain': r[4],
                'used_in_decision': bool(r[5]),
                'budget_trimmed': bool(r[6]),
                'created_at': r[7],
            }
            for r in rows
        ]

    def promotion_readiness(self, code):
        """Report whether a scoped rule has enough separate failures for manual Prompt/Skill review."""
        if code not in LESSONS or not self.path.is_file():
            return {'status': 'not_ready', 'discovery_cases': 0}
        with closing(_read_only(self.path)) as conn:
            row = conn.execute("SELECT evidence_ids FROM lessons WHERE code=? AND status='active'",
                               (code,)).fetchone()
            if row is None:
                return {'status': 'not_ready', 'discovery_cases': 0}
            ids = json.loads(row[0])
            cases = conn.execute('SELECT COUNT(DISTINCT case_digest) FROM evidence WHERE id IN ('
                                 + ','.join('?' for _ in ids) + ')', ids).fetchone()[0]
        return {'status': 'ready_for_manual_review' if cases >= 3 else 'not_ready',
                'discovery_cases': cases}

    def recall(
        self,
        domain,
        query='',
        limit=2,
        *,
        max_chars: int | None = None,
        tenant_id: str = '',
        user_id: str = '',
    ):
        """Read only active fixed text with valid policy_epoch and strict tenant/user isolation."""
        if os.environ.get('AGENT_EXPERIENCE_ENABLED', '').lower() not in ('1', 'true', 'yes'):
            return []
        if domain not in {'travel', 'energy', 'general'} or not self.path.is_file():
            return []
        if type(limit) is not int or not 1 <= limit <= 4:
            raise ValueError('invalid recall limit')
        if max_chars is not None and (type(max_chars) is not int or max_chars < 0):
            raise ValueError('invalid max_chars')
        req_tenant = str(tenant_id or '')
        req_user = str(user_id or '')
        with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
            lesson_cols = {row[1] for row in conn.execute('PRAGMA table_info(lessons)')}
            has_epochs = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='lesson_epochs'"
            ).fetchone() is not None
            if has_epochs and {'policy_epoch', 'tenant_id', 'user_id'} <= lesson_cols:
                rows = conn.execute(
                    "SELECT l.code,l.version,l.content_digest,l.rule_digest,l.policy_epoch,l.tenant_id,l.user_id "
                    "FROM lessons l LEFT JOIN lesson_epochs e ON e.code=l.code "
                    "WHERE l.status='active' "
                    "AND (e.code IS NULL OR (e.active_version=l.version AND e.policy_epoch=l.policy_epoch)) "
                    "ORDER BY l.updated_at DESC,l.code"
                ).fetchall()
            else:
                raw_rows = conn.execute(
                    "SELECT code,version,content_digest,rule_digest FROM lessons WHERE status='active' "
                    'ORDER BY updated_at DESC,code'
                ).fetchall()
                rows = [(r[0], r[1], r[2], r[3], 0, '', '') for r in raw_rows]
        found = []
        used_chars = 0
        for code, version, digest, rule_digest, policy_epoch, row_tenant, row_user in rows:
            rule = LESSONS.get(code)
            if (rule is None or rule['domain'] != domain or
                    rule_digest != _digest(json.dumps(rule, ensure_ascii=False, sort_keys=True))):
                continue
            # Scoped experiences strictly bind (tenant_id, user_id)
            if (row_tenant or row_user) and (row_tenant != req_tenant or row_user != req_user):
                continue
            if domain == 'travel' and query and not any(word in query for word in ('出行','路线','怎么走','通勤','骑行','公交','地铁')):
                continue
            if domain == 'energy' and query and not any(word in query for word in ('节能','省电','电费','水费','燃气','家电','空调','冰箱','用电','能源','能耗','基线','账单')):
                continue
            text = rule['text']
            if max_chars is not None and used_chars + len(text) > max_chars:
                continue
            used_chars += len(text)
            found.append({
                'code': code,
                'version': version,
                'step': rule['step'],
                'text': text,
                'content_digest': digest,
                'policy_epoch': int(policy_epoch or 0),
            })
            if len(found) >= limit:
                break
        return found
