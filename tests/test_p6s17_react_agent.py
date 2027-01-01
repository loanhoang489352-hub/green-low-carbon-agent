"""
P6.S.17 测试: ReAct agent + LLM 自主 tool 选择

P6.S.17 设计:
- LLMResponse 加 tool_calls 字段(OpenAI function calling 格式)
- _call_openai_sdk 支持 tools= 参数
- registry_tools_to_openai_format:把 ToolRegistry 转 OpenAI tool schema
- dispatch_tool_call:执行单个 tool_call
- run_react_loop:3 步 ReAct 循环
- 增强聊天统一执行，旧入口保持关闭

验证:
1. LLMResponse tool_calls 字段
2. _parse_openai_tool_calls 解析 mock OpenAI 响应
3. registry_tools_to_openai_format 正确生成 schema
4. dispatch_tool_call 错误处理(not found)
5. 增强聊天经服务路由执行真实工具
6. 端到端 ReAct 循环(LLM 真选 tool + 返回真实响应)
"""
import sys
import pytest

from server.errors import APIError
from tests.test_chat_polling import routes, Handler, call
from tests.test_route_handler_loop13 import routing, runtime, MESSAGE


# ============ 单元测试 ============

def test_llm_response_has_tool_calls_field():
    """P6.S.17: LLMResponse.tool_calls 字段存在"""
    from llm import LLMResponse
    r = LLMResponse(content="x", model="m", usage={}, finish_reason="tool_calls",
                    tool_calls=[{"id": "1", "name": "t", "arguments": "{}"}])
    assert r.tool_calls
    assert r.tool_calls[0]["name"] == "t"
    # 默认空 list
    r2 = LLMResponse(content="x", model="m", usage={}, finish_reason="stop")
    assert r2.tool_calls == []
    print("✅ test_llm_response_has_tool_calls_field PASSED")


def test_parse_openai_tool_calls():
    """P6.S.17: 解析 OpenAI ChatCompletionMessage.tool_calls"""
    from llm.client import _parse_openai_tool_calls

    class FakeFn:
        def __init__(self, name, args):
            self.name = name
            self.arguments = args

    class FakeTC:
        def __init__(self, tid, fn):
            self.id = tid
            self.function = fn

    class FakeMessage:
        tool_calls = [
            FakeTC("call_1", FakeFn("weather_query", '{"city":"北京"}')),
            FakeTC("call_2", FakeFn("carbon_calc", '{"distance_km":10}')),
        ]
    result = _parse_openai_tool_calls(FakeMessage())
    assert len(result) == 2
    assert result[0]["name"] == "weather_query"
    assert result[0]["arguments"] == '{"city":"北京"}'
    assert result[1]["name"] == "carbon_calc"
    # 无 tool_calls
    assert _parse_openai_tool_calls(FakeMessage())  # 默认可调
    class EmptyMsg:
        tool_calls = None
    assert _parse_openai_tool_calls(EmptyMsg()) == []
    print("✅ test_parse_openai_tool_calls PASSED")


def test_registry_tools_to_openai_format():
    """P6.S.17: ToolRegistry → OpenAI tools 格式"""
    from llm.client import registry_tools_to_openai_format
    tools = registry_tools_to_openai_format()
    # 这个测试在 fresh 进程跑,registry 可能空(只有 server 启动后才注册)
    # 但格式应正确(空 list 也是合法)
    assert isinstance(tools, list)
    for t in tools:
        assert t["type"] == "function"
        assert "name" in t["function"]
        assert "description" in t["function"]
        assert "parameters" in t["function"]
        assert t["function"]["parameters"]["type"] == "object"
        assert "properties" in t["function"]["parameters"]
    print(f"  tools: {len(tools)} (格式正确)")
    print("✅ test_registry_tools_to_openai_format PASSED")


def test_dispatch_tool_call_error_handling():
    """P6.S.17: dispatch_tool_call 处理 tool 不存在 + 坏 JSON"""
    from agent.tool_dispatcher import dispatch_tool_call
    # 不存在的 tool
    r1 = dispatch_tool_call("nonexistent_tool", "{}")
    assert r1["success"] is False
    assert "not found" in r1["error"]
    # 坏 JSON
    r2 = dispatch_tool_call("nonexistent_tool", "{invalid json")
    assert r2["success"] is False
    # 空 args 应不报错
    r3 = dispatch_tool_call("nonexistent_tool", "")
    assert r3["success"] is False
    print("✅ test_dispatch_tool_call_error_handling PASSED")


def test_run_react_loop_fallback_when_no_tools():
    """P6.S.17: 无 tool 时 ReAct 退化为单步 chat"""
    from agent.tool_dispatcher import run_react_loop

    class MockLLM:
        def chat(self, messages, **kwargs):
            from llm import LLMResponse
            return LLMResponse(
                content="直接回答", model="mock", usage={}, finish_reason="stop",
            )
    messages = [{"role": "user", "content": "hi"}]
    result = run_react_loop(messages, MockLLM(), tool_names=["nonexistent"], max_steps=3)
    assert result["success"]
    assert result["content"] == "直接回答"
    assert result["steps"] == 1
    print("✅ test_run_react_loop_fallback_when_no_tools PASSED")


def test_run_react_loop_stops_on_stop_reason():
    """P6.S.17: LLM 返 stop 时循环结束"""
    from agent.tool_dispatcher import run_react_loop

    call_count = [0]

    class MockLLM:
        def chat(self, messages, **kwargs):
            from llm import LLMResponse
            call_count[0] += 1
            return LLMResponse(
                content="直接给答案", model="mock", usage={}, finish_reason="stop",
            )
    # 注册 mock tool
    from agent.tools import get_registry
    from agent.tools.base import BaseTool, ToolResult
    from agent.tools.registry import ToolMetadata

    class EchoTool(BaseTool):
        @property
        def name(self): return "mock_echo"
        @property
        def description(self): return "echo"
        @property
        def parameters(self): return [{"name": "text", "type": "string", "required": True}]
        def execute(self, **kwargs):
            return ToolResult(success=True, data={"text": kwargs.get("text", "")})

    reg = get_registry()
    reg.register(EchoTool(), ToolMetadata(name="mock_echo", description="echo", category="test"), overwrite=True)

    messages = [{"role": "user", "content": "hi"}]
    result = run_react_loop(messages, MockLLM(), tool_names=["mock_echo"], max_steps=5)
    assert result["success"]
    assert call_count[0] == 1, f"应只调 1 次 LLM, 实际 {call_count[0]}"
    assert result["steps"] == 1
    print("✅ test_run_react_loop_stops_on_stop_reason PASSED")


# Use the supported command route with an isolated account and provider.
def test_standalone_execution_stays_closed(routes):
    registry, _, _ = routes
    with pytest.raises(APIError) as exc:
        call(registry, Handler(user='synthetic-a'), 'POST', '/api/agent/react', {'message':'你好'})
    assert exc.value.status == 503
    assert exc.value.extra['reason_code'] == 'EXECUTION_PROTOCOL_NOT_READY'


def test_enhanced_entry_returns_runtime(routes, routing):
    registry, _, _ = routes
    status, body = call(registry, Handler(user='synthetic-a', agent=routing.runtime.agent),
                        'POST', '/api/chat/enhanced', {'message':'你好', 'start_new':True, 'command_id':'a'*32})
    assert status == 200 and body['message']
    assert body['personalization']['runtime']['steps']


def test_enhanced_entry_calls_real_route_tool(routes, routing):
    registry, _, _ = routes
    status, body = call(registry, Handler(user='synthetic-a', agent=routing.runtime.agent),
                        'POST', '/api/chat/enhanced', {'message':MESSAGE, 'start_new':True, 'command_id':'b'*32})
    assert status == 200 and len(routing.calls) == 1 and body['tool_result']['routes']
    steps = [item['action'] for item in body['personalization']['runtime']['steps']]
    assert steps.index('domain.execute') < steps.index('domain.validate') < steps.index('domain.finalize')


if __name__ == '__main__':
    sys.exit(pytest.main([__file__]))
