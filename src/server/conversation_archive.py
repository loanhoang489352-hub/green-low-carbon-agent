"""Owner-scoped display reads, independent of the agent and STM writer/cache."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import sqlite3

from server.errors import APIError

MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
_UNAVAILABLE = '历史记录暂时无法读取，请稍后重试。'


def archive_path():
    from paths import SHORT_TERM_DB
    return SHORT_TERM_DB


def _owner(user_id):
    if not isinstance(user_id, str) or not user_id:
        raise APIError('UNAUTHORIZED', '需要登录')
    return user_id


def _conversation_id(value):
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', value) is None:
        raise APIError('BAD_REQUEST', 'conversation_id无效')
    return value


@contextmanager
def _archive():
    try:
        path = Path(archive_path())
        if not path.is_file():
            yield None
            return
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            yield conn
    except APIError:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
        raise APIError('DEPENDENCY_DOWN', _UNAVAILABLE) from None


def _messages(payload):
    items = json.loads(payload)
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError('invalid archive')
    return items


def _presentation(value):
    if not isinstance(value, dict) or type(value.get('schema_version')) is not int or value['schema_version'] != 1:
        return None
    # Reuse the existing pure public projection; never reinterpret old text.
    from agent.travel.presentation import presentation_snapshot, rehydrate_presentation
    tool = value.get('tool_result')
    if not isinstance(tool, dict):
        tool = {}
    status = value.get('presentation_status')
    if status in ('omitted_private_location', 'omitted_size_limit'):
        code = 'HISTORY_LOCATION_NOT_STORED' if status == 'omitted_private_location' else 'HISTORY_PRESENTATION_TOO_LARGE'
        return {'schema_version': 1, 'presentation_status': status,
                'tool_result': {'request_kind': tool.get('request_kind') if tool.get('request_kind') in ('route', 'itinerary', 'energy') else 'route',
                                'routes': [], 'code': code}}
    kind = tool.get('request_kind')
    snap = presentation_snapshot({'intent': 'energy_planning' if kind == 'energy' else 'travel_planning',
                                  'tool_result': tool, 'suggestions': value.get('suggestions', [])})
    return rehydrate_presentation(snap)


def check_archived_owner(user_id, conversation_id):
    """Reject a foreign durable conversation even after its in-memory TTL expired."""
    uid, cid = _owner(user_id), _conversation_id(conversation_id)
    with _archive() as conn:
        if conn is None:
            return
        row = conn.execute("SELECT user_id FROM conversation_meta WHERE conversation_id=?", (cid,)).fetchone()
        if row is not None and row['user_id'] != uid:
            raise APIError('FORBIDDEN', '无权访问该对话')


def _task_label(frame):
    if not isinstance(frame, dict):
        return None
    domain = frame.get('domain')
    if domain not in ('energy', 'travel'):
        return None
    return {'domain': domain, 'domain_label': '家庭节能' if domain == 'energy' else '低碳出行'}


def _public_personalization(raw):
    """Persist just UI state. No snapshots of editable facts, plans, goals or location."""
    if not isinstance(raw, dict):
        return None
    out = {}
    if raw.get('plan_stage') in ('intake', 'draft', 'confirmed', 'post_action'):
        out['plan_stage'] = raw['plan_stage']
    if raw.get('travel_stage') in ('intake', 'choosing', 'confirmed'):
        out['travel_stage'] = raw['travel_stage']
    url = raw.get('html_report_url')
    if isinstance(url, str) and re.fullmatch(
            r'/api/reports/by-user/[A-Za-z0-9_-]{1,128}/\d{4}/\d{2}/[A-Za-z0-9_-]{1,160}\.html', url):
        out['html_report_url'] = url

    stack = raw.get('task_stack')
    if isinstance(stack, dict):
        active = _task_label(stack.get('active'))
        suspended = stack.get('suspended')
        frames = [_task_label(i) for i in suspended[:8]] if isinstance(suspended, list) else []
        frames = [i for i in frames if i]
        out['task_stack'] = {'active': active, 'suspended': frames, 'total_live': len(frames) + int(bool(active))}

    def counter(obj, key):
        value = obj.get(key)
        return value if type(value) is int and 0 <= value <= 10**9 else 0

    recall = raw.get('memory_recall')
    if isinstance(recall, dict):
        out['memory_recall'] = {
            'tier0_active': recall.get('tier0_active') is True,
            'tier0_version': counter(recall, 'tier0_version'),
            'recalled_count': counter(recall, 'recalled_count'),
        }
    telemetry = raw.get('knowledge_telemetry')
    if isinstance(telemetry, dict):
        counts = {key: counter(telemetry, key) for key in ('graph_hits', 'rag_hits', 'wiki_pages')}
        if telemetry.get('graph_backend') in ('v1_lexical', 'neo4j_live', 'neo4j', 'local_ontology_fallback', 'none'):
            counts['graph_backend'] = telemetry['graph_backend']
        out['knowledge_telemetry'] = counts
    return out or None


def _display_message(item):
    if item.get('role') not in ('user', 'assistant') or not isinstance(item.get('content'), str):
        return None
    value = {'role': item['role'], 'content': item['content'],
             'timestamp': item.get('timestamp') if isinstance(item.get('timestamp'), str) else None,
             'metadata': {}}
    meta = item.get('metadata')
    if item['role'] == 'assistant' and isinstance(meta, dict):
        from agent.travel.public_plan_reference import optional_reference
        reference = optional_reference(meta.get('public_plan_ref'))
        if reference is not None:
            value['metadata']['public_plan_ref'] = reference
        if isinstance(meta.get('intent'), str) and len(meta['intent']) <= 80:
            value['metadata']['intent'] = meta['intent']
        presentation = _presentation(meta.get('presentation'))
        if presentation is not None:
            value['metadata']['presentation'] = presentation
        pers = _public_personalization(meta.get('personalization'))
        if pers is not None:
            if (presentation or {}).get('presentation_status') == 'omitted_private_location':
                pers.pop('html_report_url', None)
            value['metadata']['personalization'] = pers
    return value


def read_history(user_id, conversation_id):
    """Read one durable owned archive; unknown/foreign/unowned are identical."""
    user_id, conversation_id = _owner(user_id), _conversation_id(conversation_id)
    with _archive() as conn:
        row = None if conn is None else conn.execute(
            'SELECT CASE WHEN length(CAST(c.payload AS BLOB))<=? THEN c.payload END AS payload '
            'FROM conversations c JOIN conversation_meta m ON m.conversation_id=c.conversation_id '
            'WHERE c.conversation_id=? AND m.user_id=?',
            (MAX_ARCHIVE_BYTES, conversation_id, user_id)).fetchone()
        if row is None:
            raise APIError('NOT_FOUND', '未找到该对话')
        if row['payload'] is None:
            raise APIError('DEPENDENCY_DOWN', _UNAVAILABLE)
        history = [value for item in _messages(row['payload']) if (value := _display_message(item)) is not None]
    # Resolve at most the latest travel display, outside the archive read lock.
    # Keep the original omission notice on any mismatch or missing evidence.
    for item in reversed(history):
        meta = item['metadata']
        view = meta.get('presentation') or {}
        kind = (view.get('tool_result') or {}).get('request_kind')
        if kind not in ('itinerary', 'route'):
            continue
        if kind == 'itinerary' and view.get('presentation_status') == 'omitted_size_limit':
            from server.public_plan_archive import state_path
            from agent.travel.public_plan import archived_day_map
            recovered = archived_day_map(state_path(), user_id, conversation_id, meta)
            if recovered:
                meta['presentation'] = recovered
        break
    return history


def list_conversations(user_id, limit=30):
    """Bounded owner metadata and a public message preview, never STM init."""
    user_id = _owner(user_id)
    try:
        limit = max(1, min(int(limit), 100))
    except (TypeError, ValueError, OverflowError):
        limit = 30
    with _archive() as conn:
        if conn is None:
            return []
        rows = conn.execute(
            'SELECT m.conversation_id,m.message_count,m.created_at,m.last_activity, '
            'CASE WHEN length(CAST(c.payload AS BLOB))<=? THEN c.payload END AS payload '
            'FROM conversation_meta m JOIN conversations c ON c.conversation_id=m.conversation_id '
            'WHERE m.user_id=? ORDER BY m.last_activity DESC,m.conversation_id LIMIT ?',
            (MAX_ARCHIVE_BYTES, user_id, limit)).fetchall()
        result = []
        for row in rows:
            preview = ''
            try:
                messages = _messages(row['payload'])
                visible = [item for item in messages if item.get('role') in ('user', 'assistant') and isinstance(item.get('content'), str)]
                first = next((item for item in visible if item['role'] == 'user' and item['content'].strip()), visible[-1] if visible else {})
                preview = first.get('content', '').strip().replace('\n', ' ')[:40]
            except (ValueError, TypeError, RecursionError):
                pass  # Metadata still identifies the archive; never invent text.
            result.append({key: row[key] for key in ('conversation_id', 'message_count', 'created_at', 'last_activity')})
            result[-1]['preview'] = preview
        return result
