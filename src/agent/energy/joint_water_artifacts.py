"""Immutable joint-water sub-artifacts bound to an owned saved-plan revision."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import uuid

from .joint_water import evaluate_shower_joint_effect

MAX_BYTES = 16 * 1024 * 1024
SCHEMA = '''CREATE TABLE IF NOT EXISTS energy_joint_water_artifacts (
 artifact_id TEXT PRIMARY KEY, artifact_version INTEGER NOT NULL,
 user_id TEXT NOT NULL, request_id TEXT NOT NULL, request_sha256 TEXT NOT NULL,
 plan_id TEXT NOT NULL, plan_revision_sha256 TEXT NOT NULL, result_json TEXT NOT NULL,
 result_sha256 TEXT NOT NULL,
 UNIQUE(user_id,request_id))'''


class JointWaterError(RuntimeError):
    def __init__(self, code):
        self.code=code
        super().__init__(code)


def _id(value):
    if not isinstance(value,str) or re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',value) is None:
        raise JointWaterError('BAD_REQUEST')
    return value


def _json(value):
    try:
        text=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        if len(text.encode('utf-8'))>MAX_BYTES:raise ValueError()
        return text
    except (TypeError,ValueError,OverflowError,RecursionError,UnicodeError):
        raise JointWaterError('BAD_REQUEST') from None


def _conn(path,readonly=False):
    conn=sqlite3.connect(Path(path).resolve().as_uri()+('?mode=ro' if readonly else '?mode=rw'),uri=True,timeout=5)
    conn.row_factory=sqlite3.Row
    return conn


def _plan(conn,user,plan_id):
    row=conn.execute('''SELECT CASE WHEN typeof(plan_json)='text'
        AND length(CAST(plan_json AS BLOB))<=? THEN plan_json END AS payload,status
        FROM household_plans WHERE user_id=? AND plan_id=?''',(MAX_BYTES,user,plan_id)).fetchone()
    if row is None:raise JointWaterError('NOT_FOUND')
    if row['payload'] is None:raise JointWaterError('DEPENDENCY_DOWN')
    try:data=json.loads(row['payload'])
    except (ValueError,RecursionError):raise JointWaterError('DEPENDENCY_DOWN') from None
    if not isinstance(data,dict) or data.get('id')!=plan_id or data.get('user_id')!=user:
        raise JointWaterError('DEPENDENCY_DOWN')
    if data.get('blocked') or row['status']=='blocked':raise JointWaterError('CONFLICT')
    return hashlib.sha256(row['payload'].encode('utf-8')).hexdigest()


def plan_reference(path,user,plan_id):
    _id(user);_id(plan_id)
    try:
        with closing(_conn(path,True)) as conn:
            conn.execute('BEGIN')
            revision=_plan(conn,user,plan_id)
            return {'plan_id':plan_id,'plan_revision_sha256':revision}
    except sqlite3.Error:raise JointWaterError('DEPENDENCY_DOWN') from None


def _table_exists(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='energy_joint_water_artifacts'").fetchone() is not None


def _level(conn,user):
    row=conn.execute('SELECT delegation_level FROM household_profiles WHERE user_id=?',(user,)).fetchone()
    level=1 if row is None or row[0] is None else row[0]
    if type(level) is not int or level not in (0,1,2,3):raise JointWaterError('DEPENDENCY_DOWN')
    return level


def create_artifact(path,user,body):
    _id(user)
    if not isinstance(body,dict):raise JointWaterError('BAD_REQUEST')
    request_id=_id(body.get('request_id'));plan_id=_id(body.get('plan_id'))
    revision=body.get('plan_revision_sha256')
    if not isinstance(revision,str) or re.fullmatch('[0-9a-f]{64}',revision) is None:
        raise JointWaterError('BAD_REQUEST')
    if 'confirm' in body and type(body['confirm']) is not bool:raise JointWaterError('BAD_REQUEST')
    payload={k:body.get(k) for k in ('plan_id','plan_revision_sha256','baseline','intervention')}
    fingerprint=hashlib.sha256(_json(payload).encode('utf-8')).hexdigest()
    try:
        with closing(_conn(path)) as conn:
            conn.execute('BEGIN IMMEDIATE')
            if _plan(conn,user,plan_id)!=revision:raise JointWaterError('CONFLICT')
            level=_level(conn,user)
            if _table_exists(conn):
                old=conn.execute('''SELECT request_sha256,artifact_id,result_sha256,
                    CASE WHEN typeof(result_json)='text' AND length(CAST(result_json AS BLOB))<=?
                    THEN result_json END AS result_json FROM energy_joint_water_artifacts
                    WHERE user_id=? AND request_id=?''',(MAX_BYTES,user,request_id)).fetchone()
                if old:
                    if old['request_sha256']!=fingerprint:raise JointWaterError('CONFLICT')
                    return {'persisted':True,'replayed':True,'artifact':_decode(old['result_json'],old['result_sha256'],old['artifact_id'],plan_id,revision)}
            identity='joint-'+uuid.uuid4().hex
            estimate=evaluate_shower_joint_effect(body.get('baseline'),body.get('intervention'),
                {'plan_id':plan_id,'artifact_version':1})
            if 'bindings' in estimate:
                estimate['bindings']={'artifact_id':identity,'artifact_version':1,
                    'source_plan_id':plan_id,'source_plan_snapshot_sha256':revision}
                estimate['inputs']={**{k:body['baseline'][k] for k in
                    ('flow_lpm_before','minutes_before','household_shower_count')},
                    **{k:body['intervention'][k] for k in ('flow_lpm_after','minutes_after')},
                    'flow_unit':'L/min','duration_unit':'min','count_unit':'household_events'}
            # API projection distinguishes the new artifact version from the
            # legacy source plan, whose revision is identified by a snapshot SHA.
            artifact={'schema_version':1,'artifact_id':identity,'artifact_version':1,
                'source_plan_reference':{'plan_id':plan_id,'plan_revision_sha256':revision},
                'calculation':estimate,'plan_total':None,'verified_savings':None}
            persist=level in (0,1) or level==2 and body.get('confirm') is True
            if not persist or estimate['status'] not in ('estimated_from_explicit_inputs','estimated_increase'):
                return {'persisted':False,'confirmation_required':level==2,
                        'echo_only':level==3,'artifact':artifact}
            text=_json(artifact)
            conn.execute(SCHEMA)
            conn.execute('INSERT INTO energy_joint_water_artifacts VALUES (?,?,?,?,?,?,?,?,?)',
                (identity,1,user,request_id,fingerprint,plan_id,revision,text,hashlib.sha256(text.encode('utf-8')).hexdigest()))
            conn.commit()
            return {'persisted':True,'replayed':False,'artifact':artifact}
    except sqlite3.Error:raise JointWaterError('DEPENDENCY_DOWN') from None


def _decode(value,digest,identity,plan_id,revision):
    if not isinstance(value,str) or len(value.encode('utf-8'))>MAX_BYTES:
        raise JointWaterError('DEPENDENCY_DOWN')
    if hashlib.sha256(value.encode('utf-8')).hexdigest()!=digest:
        raise JointWaterError('DEPENDENCY_DOWN')
    try:result=json.loads(value)
    except (ValueError,RecursionError):raise JointWaterError('DEPENDENCY_DOWN') from None
    if (not isinstance(result,dict) or type(result.get('schema_version')) is not int or result['schema_version']!=1
        or type(result.get('artifact_version')) is not int or result['artifact_version']!=1
        or result.get('artifact_id')!=identity
        or result.get('source_plan_reference')!={'plan_id':plan_id,'plan_revision_sha256':revision}
        or not isinstance(result.get('calculation'),dict)
        or result['calculation'].get('bindings')!={'artifact_id':identity,'artifact_version':1,
            'source_plan_id':plan_id,'source_plan_snapshot_sha256':revision}):
        raise JointWaterError('DEPENDENCY_DOWN')
    return result


def read_artifact(path,user,identity):
    _id(user);_id(identity)
    try:
        with closing(_conn(path,True)) as conn:
            conn.execute('BEGIN')
            if not _table_exists(conn):raise JointWaterError('NOT_FOUND')
            row=conn.execute('''SELECT plan_id,plan_revision_sha256,result_sha256,
                CASE WHEN typeof(result_json)='text' AND length(CAST(result_json AS BLOB))<=?
                THEN result_json END AS result_json FROM energy_joint_water_artifacts
                WHERE user_id=? AND artifact_id=?''',(MAX_BYTES,user,identity)).fetchone()
            if row is None:raise JointWaterError('NOT_FOUND')
            result=_decode(row['result_json'],row['result_sha256'],identity,row['plan_id'],row['plan_revision_sha256'])
            try:current=_plan(conn,user,row['plan_id'])==row['plan_revision_sha256']
            except JointWaterError as error:
                if error.code not in ('NOT_FOUND','CONFLICT'):raise
                current=False
            return {'artifact':result,'current_plan_revision':current}
    except sqlite3.Error:raise JointWaterError('DEPENDENCY_DOWN') from None
