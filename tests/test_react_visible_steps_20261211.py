from agent.trace import Trace
from agent import tool_dispatcher
from llm import LLMResponse


def test_react_trace_shows_decision_observation_and_terminal_without_arguments(monkeypatch):
    monkeypatch.setattr(tool_dispatcher, 'registry_tools_to_openai_format', lambda names: [
        {'type': 'function', 'function': {'name': 'synthetic_lookup', 'description': 'lookup',
          'parameters': {'type': 'object', 'properties': {}}}}])
    monkeypatch.setattr(tool_dispatcher, 'dispatch_tool_call',
                        lambda *args, **kwargs: {'success': True, 'output': {'value': 'synthetic'}})

    class Model:
        calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(content='', model='synthetic', usage={},
                    finish_reason='tool_calls', tool_calls=[{'id': 'call-1',
                    'name': 'synthetic_lookup', 'arguments': '{"private_location":"secret"}'}])
            return LLMResponse(content='完成', model='synthetic', usage={}, finish_reason='stop')

    trace = Trace()
    result = tool_dispatcher.run_react_loop([{'role': 'user', 'content': '合成问题'}],
        Model(), tool_names=['synthetic_lookup'], max_steps=3, trace=trace)
    assert result['success'] and result['steps'] == 2
    labels = [entry['label'] for entry in trace.to_dict()]
    assert '确定本轮工具调用范围' in labels
    assert '决定调用工具' in labels
    assert '观察工具结果' in labels
    assert '决定收尾并生成回答' in labels
    assert 'secret' not in str(trace.to_dict())
