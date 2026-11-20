"""Authenticated explicit cancellation without loading the chat agent or writers."""
from server.conversation_archive import _owner, _conversation_id
from server.errors import APIError


def state_path():
    from paths import DATA_DIR
    return DATA_DIR / 'dialogue_state.db'


def cancel_run(user_id, data):
    user_id = _owner(user_id)
    from agent.run_cancellation import request_run_cancel, validate_scope, RunCancellationUnavailable
    try:
        if type(data) is not dict or set(data) != {'conversation_id', 'run_id'}:
            raise ValueError('invalid cancellation fields')
        _conversation_id(data['conversation_id'])
        validate_scope(user_id, data['conversation_id'], data['run_id'])
        result = request_run_cancel(state_path(), user_id, data['conversation_id'], data['run_id'])
    except (ValueError, TypeError, APIError):
        raise APIError('BAD_REQUEST', '运行取消参数无效。') from None
    except RunCancellationUnavailable:
        raise APIError('DEPENDENCY_DOWN', '运行取消记录暂时不可用，请稍后重试。') from None
    if result is None:
        raise APIError('NOT_FOUND', '本轮处理记录不存在或无法读取。')
    return result


def cancel_admission(user_id, data):
    user_id = _owner(user_id)
    from agent.job_cancellation import request_admission_cancel, validate_scope, JobCancellationUnavailable
    try:
        if type(data) is not dict or set(data) != {'command_id', 'job_id'}:
            raise ValueError('invalid admission cancellation fields')
        validate_scope(user_id, data['command_id'], data['job_id'])
        result = request_admission_cancel(state_path(), user_id, data['command_id'], data['job_id'])
    except JobCancellationUnavailable:
        raise APIError('DEPENDENCY_DOWN', '接收阶段停止记录暂时不可用，请重新核对本轮状态。') from None
    except (ValueError, TypeError):
        raise APIError('BAD_REQUEST', '接收阶段停止参数无效。') from None
    if result is None:
        raise APIError('NOT_FOUND', '本轮处理记录不存在或无法读取。')
    return result
