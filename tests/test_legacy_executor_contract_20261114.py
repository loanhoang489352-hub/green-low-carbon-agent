import threading
from types import SimpleNamespace
from agent.tools.base import ToolResult, ToolStatus
from agent.tools.executor import ToolExecutor


def test_failure_result_preserves_failure():
    executor=ToolExecutor()
    tool=SimpleNamespace(execute=lambda:ToolResult(success=False,error='no route'))
    try:
        result=executor.execute(tool)
        assert not result.success
        assert tool._status==ToolStatus.FAILED
    finally:executor.shutdown()


def test_sync_failure_preserves_failure():
    executor=ToolExecutor()
    tool=SimpleNamespace(execute=lambda:ToolResult(success=False,error='no route'))
    try:
        assert not executor.execute_sync(tool).success
        assert tool._status==ToolStatus.FAILED
    finally:executor.shutdown()


def test_running_timeout_never_retries():
    gate=threading.Event(); calls=[]
    def execute():
        calls.append(1);gate.wait(5);return ToolResult(success=True)
    executor=ToolExecutor(max_workers=4,max_retries=2)
    tool=SimpleNamespace(execute=execute)
    try:
        result=executor.execute(tool,timeout=.02)
        assert len(calls)==1
        assert result.metadata['attempts']==1
        assert result.metadata['outcome_unknown'] is True
        assert tool._status==ToolStatus.TIMEOUT
    finally:gate.set();executor.shutdown()


def test_queued_timeout_is_cancelled():
    gate=threading.Event();calls=[]
    executor=ToolExecutor(max_workers=1,max_retries=0)
    blocker=executor._executor.submit(lambda:gate.wait(5))
    tool=SimpleNamespace(execute=lambda:(calls.append(1),ToolResult(success=True))[1])
    try:
        result=executor.execute(tool,timeout=.02)
        assert result.metadata['outcome_unknown'] is False
        gate.set();blocker.result(1)
        executor._executor.submit(lambda:None).result(1)
        assert calls==[]
    finally:gate.set();executor.shutdown()


def test_success_and_exception_retry(monkeypatch):
    monkeypatch.setattr('agent.tools.executor.time.sleep',lambda _:None)
    executor=ToolExecutor(max_retries=1);calls=[]
    def execute():
        calls.append(1)
        if len(calls)==1:raise ValueError('transient')
        return ToolResult(success=True,data='ok')
    tool=SimpleNamespace(execute=execute)
    try:
        assert executor.execute(tool).data=='ok'
        assert len(calls)==2 and tool._status==ToolStatus.SUCCESS
    finally:executor.shutdown()
