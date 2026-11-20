"""Provider overrides must bound explanation attempts without hidden sleeps."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from llm import client as module
from agent.energy.response import explanation_call_options


def test_minimax_zero_retries_means_one_attempt_and_no_final_sleep(monkeypatch):
    client = module.MiniMaxClient.__new__(module.MiniMaxClient)
    client.model, client.temperature, client.max_tokens = 'fixture', .2, 500
    client._max_retries, client._rate_limit_delay = 3, 1
    create = Mock(side_effect=TimeoutError('synthetic timeout'))
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(module, '_should_use_mock', lambda _: False)
    monkeypatch.setattr(module.time, 'sleep', lambda _: pytest.fail('no retry budget must not sleep'))
    result = client.chat([{'role':'user','content':'fixture'}], timeout=7, max_retries=0)
    assert result.error == 'timeout' and create.call_count == 1
    assert create.call_args.kwargs['timeout'] == 7


def test_baidu_respects_timeout_and_zero_retries(monkeypatch):
    import requests
    client = module.BaiduClient.__new__(module.BaiduClient)
    client.model, client.temperature, client.max_tokens = 'fixture', .2, 500
    client._access_token = 'synthetic-token'
    post = Mock(side_effect=TimeoutError('synthetic timeout'))
    monkeypatch.setattr(module, '_should_use_mock', lambda _: False)
    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(module.time, 'sleep', lambda _: pytest.fail('no retry budget must not sleep'))
    result = client.chat([{'role':'user','content':'fixture'}], timeout=7, max_retries=0)
    assert result.error == 'timeout' and post.call_count == 1
    assert post.call_args.kwargs['timeout'] == 7


@pytest.mark.parametrize('kind,model', [(module.DeepSeekClient, 'deepseek-reasoner'),
                                     (module.MiniMaxClient, 'MiniMax-M3')])
def test_short_explanation_keeps_model_and_passes_official_thinking_control(monkeypatch, kind, model):
    client = kind.__new__(kind)
    client.model, client.temperature, client.max_tokens = model, .2, 500
    client._max_retries, client._rate_limit_delay = 3, 1
    message = SimpleNamespace(content='{"explanation":"只依据家庭设备，优先检查设置和维护。"}', tool_calls=None)
    response = SimpleNamespace(model=model, usage=SimpleNamespace(),
                               choices=[SimpleNamespace(message=message, finish_reason='stop')])
    create = Mock(return_value=response)
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(module, '_should_use_mock', lambda _: False)
    monkeypatch.setattr(module.time, 'sleep', lambda _: pytest.fail('short explanation has no retry'))
    opts = explanation_call_options(client)
    result = client.chat([{'role': 'user', 'content': 'synthetic fixture'}], **opts)
    assert result.content and not result.error and create.call_count == 1
    assert client.model == model and create.call_args.kwargs['model'] == model
    assert create.call_args.kwargs['max_tokens'] == 500
    assert create.call_args.kwargs['extra_body'] == {'thinking': {'type': 'disabled'}}
    assert create.call_args.kwargs['timeout'] == 18


def test_always_thinking_model_has_output_room_without_retry_or_model_switch():
    client = module.MiniMaxClient.__new__(module.MiniMaxClient)
    client.model = 'MiniMax-M2.7'
    options = explanation_call_options(client)
    assert options['max_tokens'] == 2000 and 'thinking' not in options
    assert options['max_retries'] == 0 and options['timeout'] == 18
    assert client.model == 'MiniMax-M2.7'
