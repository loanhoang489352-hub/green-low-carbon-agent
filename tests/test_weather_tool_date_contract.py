import json
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest

from agent.skills.builtin import WeatherTool
from utils import web_search


@pytest.fixture
def provider(monkeypatch):
    queries = []
    forecasts = {'daily': {'time': ['2026-11-24'], 'weather_code': [61],
                           'temperature_2m_min': [0], 'temperature_2m_max': [8],
                           'precipitation_probability_max': [0]}}

    def request(req, timeout):
        url = urlsplit(req.full_url)
        queries.append(parse_qs(url.query))
        payload = ({'results': [{'latitude': 32, 'longitude': 119}]}
                   if url.path == '/v1/search' else forecasts)
        return BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(web_search, 'urlopen', request)
    return queries, forecasts


def test_weather_tool_queries_requested_day(provider):
    queries, _ = provider
    result = WeatherTool().execute(city='南京', date='2026-11-24')
    assert result.success
    assert queries[-1]['start_date'] == queries[-1]['end_date'] == ['2026-11-24']
    assert queries[-1]['timezone'] == ['auto']
    assert '0–8°C' in result.data['weather'] and '0%' in result.data['weather']


@pytest.mark.parametrize('change', [{'time': ['2026-11-25']}, {'weather_code': [None]}])
def test_weather_tool_rejects_unusable_forecast(provider, change):
    _, forecast = provider
    forecast['daily'].update(change)
    assert not WeatherTool().execute(city='南京', date='2026-11-24').success


def test_weather_tool_rejects_invalid_date_before_network(provider):
    queries, _ = provider
    assert not WeatherTool().execute(city='南京', date='2026-02-30').success
    assert queries == []


def test_weather_tool_without_date_still_queries_current(provider):
    queries, forecast = provider
    forecast['current_weather'] = {'time': '2026-11-23T12:00', 'temperature': 0}
    result = WeatherTool().execute(city='南京')
    assert result.success and '0°C' in result.data['weather']
    assert queries[-1]['current_weather'] == ['true'] and 'start_date' not in queries[-1]
