"""Bounded, keyless discovery of public travel reading for explicit requests.

Only a public destination city leaves the process. Search results are links, not
verified article claims or personalized endorsements.
"""
from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import re
import time
import xml.etree.ElementTree as ET


_ASK = re.compile(r'游记|旅行帖子|旅游帖子|相关帖子|相关阅读|旅行攻略|旅游攻略')
_CITY = re.compile(r'^[\u4e00-\u9fffA-Za-z0-9· ]{2,24}$')
_TOPIC = re.compile(r'游记|攻略|旅行|旅游|低碳|绿色|步行|公交|地铁|骑行')
_CACHE: dict[str, tuple[float, dict]] = {}
_LOCK = Lock()


def wants_reading(text: str) -> bool:
    return bool(_ASK.search(str(text or '')))


def search_url(city: str) -> str | None:
    city = str(city or '').strip()
    if not _CITY.fullmatch(city):
        return None
    return 'https://www.bing.com/search?' + urlencode({'q': city + ' 绿色旅行 游记 攻略'})


def _safe_result_url(raw: str) -> tuple[str, str] | None:
    try:
        parsed = urlsplit(raw.strip())
        host = (parsed.hostname or '').lower()
        if (parsed.scheme != 'https' or not host or parsed.username or parsed.password
                or parsed.port is not None or len(raw) > 800 or not re.fullmatch(r'[a-z0-9.-]+', host)
                or host in ('localhost', 'www.bing.com', 'bing.com') or host.endswith(('.local', '.internal'))):
            return None
        return raw, host
    except ValueError:
        return None


def parse_rss(payload: bytes, city: str) -> list[dict]:
    if len(payload) > 128 * 1024:
        return []
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return []
    target = city.removesuffix('市').removesuffix('区')
    seen, results = set(), []
    for item in root.findall('.//item')[:20]:
        title = (item.findtext('title') or '').strip()
        address = _safe_result_url(item.findtext('link') or '')
        if not address or not title or len(title) > 160 or target not in title or not _TOPIC.search(title):
            continue
        if address[0] in seen:
            continue
        seen.add(address[0])
        results.append({'title': title, 'url': address[0], 'source': address[1]})
        if len(results) == 3:
            break
    return results


def search_reading(city: str) -> dict:
    """At most one two-second public-city RSS request per uncached query."""
    link = search_url(city)
    if link is None:
        return {'status': 'invalid_city', 'results': []}
    now = time.monotonic()
    with _LOCK:
        cached = _CACHE.get(link)
        if cached and cached[0] > now:
            return {**cached[1], 'cache_status': 'hit'}
    request = Request(link + '&format=rss', headers={'User-Agent': 'GreenAgent/1.0 (+public travel reading)'})
    try:
        with urlopen(request, timeout=2) as response:
            if response.status != 200 or 'xml' not in response.headers.get('Content-Type', '').lower():
                raise ValueError('not_rss')
            payload = response.read(128 * 1024 + 1)
        results = parse_rss(payload, str(city).strip())
        status = 'found' if results else 'no_relevant_results'
    except Exception:
        results, status = [], 'unavailable'
    data = {'status': status, 'results': results, 'search_url': link,
            'searched_at': datetime.now(timezone.utc).isoformat()}
    with _LOCK:
        _CACHE[link] = (now + (6 * 3600 if results else 300), data)
        if len(_CACHE) > 64:
            _CACHE.pop(next(iter(_CACHE)))
    return data


__all__ = ['wants_reading', 'search_url', 'parse_rss', 'search_reading']
