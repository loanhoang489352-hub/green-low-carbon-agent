"""Cold owner-scoped HTTP adaptation of final public journey records."""
from types import SimpleNamespace
from urllib.parse import parse_qs

from server.conversation_archive import _owner, _conversation_id
from server.errors import APIError

_BAD_REQUEST = '公共行程版本参数无效。'
_NOT_FOUND = '未找到该公共行程版本记录。'
_UNAVAILABLE = '公共行程版本记录暂时无法读取，请稍后重试。'


def state_path():
    from paths import DATA_DIR
    return DATA_DIR / 'dialogue_state.db'


def _query(raw_query, keys):
    from agent.travel.public_plan import _id
    try:
        if not isinstance(raw_query, str) or len(raw_query) > 1024:
            raise ValueError('query size')
        fields = parse_qs(raw_query, keep_blank_values=True, strict_parsing=True,
                          encoding='utf-8', errors='strict', max_num_fields=len(keys))
        if set(fields) != set(keys) or any(len(values) != 1 or not values[0] for values in fields.values()):
            raise ValueError('query fields')
        values = {key: fields[key][0] for key in keys}
        _conversation_id(values['conversation_id'])
        for key in keys:
            if key != 'conversation_id': _id(values[key])
        return values
    except (ValueError, TypeError, APIError):
        raise APIError('BAD_REQUEST', _BAD_REQUEST) from None


def _read(user_id, raw_query, *, comparison):
    user_id = _owner(user_id)  # Authentication precedes parsing and all storage access.
    keys = ('conversation_id', 'left_run_id', 'right_run_id') if comparison else ('conversation_id', 'run_id')
    values = _query(raw_query, keys)
    from agent.run_journal import RunJournal, RunJournalUnavailable
    try:
        journal = RunJournal(SimpleNamespace(path=state_path()))
        result = (journal.compare_public_plans(user_id, **values) if comparison else
                  journal.public_plan(user_id, **values))
    except (RunJournalUnavailable, OSError):
        raise APIError('DEPENDENCY_DOWN', _UNAVAILABLE) from None
    if result is None:
        raise APIError('NOT_FOUND', _NOT_FOUND)
    return result


def read_public_plan(user_id, raw_query):
    return _read(user_id, raw_query, comparison=False)


def read_public_plan_comparison(user_id, raw_query):
    return _read(user_id, raw_query, comparison=True)
