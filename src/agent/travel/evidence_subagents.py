"""Two bounded, read-only itinerary evidence specialists.

No model, plugin or general tool registry is exposed to a specialist. They
share the owning RunContext for cancellation and provider budgets, but run on
a separate, bounded pool from the HTTP/chat workers. An in-flight timeout is
never retried, since the provider request might still complete.
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError
from contextvars import copy_context
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import BoundedSemaphore
import hashlib
import os
import re
import time
from urllib.parse import urlsplit

from agent.run_context import admit_tool, current_run
from agent.trace import JobCancelled


_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix='travel-evidence')
_SLOTS = BoundedSemaphore(4)
_KINDS = frozenset({'hotel', 'reading'})


@dataclass(frozen=True)
class EvidenceTask:
    kind: str
    city: str
    task_id: str
    task_version: int
    anchor: dict | None = None


def pilot_eligible(model: dict, task: dict) -> bool:
    """An explicit intercity, multi-day, versioned task only."""
    if os.environ.get('GREEN_AGENT_READONLY_SUBAGENTS', '1') != '1':
        return False
    try:
        percent = int(os.environ.get('GREEN_AGENT_READONLY_SUBAGENTS_PERCENT', '100'))
    except ValueError:
        return False
    if not 1 <= percent <= 100 or not isinstance(task, dict) or not task.get('user_id'):
        return False
    bucket = int.from_bytes(hashlib.sha256(str(task['user_id']).encode('utf-8')).digest()[:4], 'big') % 100
    if bucket >= percent:
        return False
    from agent.travel.request import normalize_city

    if not isinstance(model, dict) or not isinstance(task, dict):
        return False
    raw_origin = str(model.get('origin') or '').strip()
    origin = normalize_city(raw_origin)[0]
    if origin is None:
        # Accept only an explicit named city station, never a fuzzy address.
        station_city = re.sub(r'(?:高铁站|火车站|[东南西北]?站)$', '', raw_origin)
        if station_city != raw_origin:
            origin = normalize_city(station_city)[0]
    city = model.get('base_city')
    return bool(type(model.get('duration_days')) is int and model['duration_days'] >= 2
                and origin and city and origin != city
                and isinstance(task.get('task_id'), str) and task['task_id']
                and type(task.get('version')) is int)


def _run(task: EvidenceTask, cancel_event):
    """A fixed specialist plan: validate scope, acquire, validate, return."""
    run = current_run()
    if run is None:
        raise RuntimeError('parent run required')
    run.checkpoint()
    if cancel_event is not None and cancel_event.is_set():
        raise JobCancelled()
    source = '高德地点检索 API' if task.kind == 'hotel' else '公开 RSS 搜索链接'
    if task.kind == 'hotel':
        from agent.travel.journey import _Budget, _city, lookup_hotels

        if not isinstance(task.anchor, dict) or not task.anchor.get('name'):
            return {'status': 'invalid_scope', 'data': [], 'source': source}
        budget = _Budget(cancel_event)
        budget.deadline = min(budget.deadline, time.monotonic() + 7.0)
        hotels = lookup_hotels(task.city, os.environ.get('GAODE_API_KEY', ''), budget,
                               anchor=dict(task.anchor))
        valid = all(isinstance(item, dict) and item.get('status') == 'verified'
                    and item.get('source') == source
                    and item.get('search_scope') == 'confirmed_stop_nearby'
                    and item.get('anchor_name') == task.anchor['name']
                    and _city(item.get('city')) == _city(task.city) for item in hotels)
        if not valid:
            return {'status': 'invalid_evidence', 'data': [], 'source': source}
        data = hotels
        status = 'found' if hotels else 'no_results'
    elif task.kind == 'reading':
        from agent.travel.reading import search_reading

        result = search_reading(task.city)
        items = result.get('results') or []
        valid = (isinstance(items, list) and len(items) <= 3 and
                 all(isinstance(item, dict) and
                     urlsplit(str(item.get('url') or '')).scheme == 'https' and
                     item.get('source') == urlsplit(item['url']).hostname for item in items))
        if not valid:
            return {'status': 'invalid_evidence', 'data': [], 'source': source}
        data = result
        status = result.get('status') if result.get('status') in (
            'found', 'no_relevant_results', 'unavailable', 'invalid_city') else 'invalid_evidence'
    else:
        raise ValueError('unregistered evidence specialist')
    run.checkpoint()
    return {'status': status, 'data': data, 'source': source,
            'observed_at': datetime.now(timezone.utc).isoformat()}


class EvidenceDispatcher:
    """Per-parent limiter; a rejected/late child never mutates parent state."""

    def __init__(self, owner, conversation_id, task_id, task_version, cancel_event=None):
        self.owner = str(owner)
        self.conversation_id = str(conversation_id)
        self.task_id = str(task_id)
        self.task_version = task_version
        self.cancel_event = cancel_event
        self._jobs: dict[str, Future] = {}
        self._specs: dict[str, EvidenceTask] = {}

    def submit(self, kind, city, *, anchor=None):
        if kind not in _KINDS or kind in self._jobs or len(self._jobs) >= 2:
            return False
        run = current_run()
        if run is None:
            return False
        run.assert_owner(self.owner, self.conversation_id)
        run.checkpoint()
        if run.budget.tool_calls >= run.budget.max_tool_calls:
            return False
        if run.run_id is None or not _SLOTS.acquire(blocking=False):
            return False
        task = EvidenceTask(kind, str(city), self.task_id, self.task_version,
                            dict(anchor) if isinstance(anchor, dict) else None)
        context = copy_context()
        try:
            admit_tool()
            future = _POOL.submit(context.run, _run, task, self.cancel_event)
        except BaseException:
            _SLOTS.release()
            raise
        future.add_done_callback(lambda _: _SLOTS.release())
        self._jobs[kind] = future
        self._specs[kind] = task
        return True

    def collect(self, kind, *, timeout_seconds=7.5):
        future = self._jobs.get(kind)
        if future is None:
            return {'status': 'not_dispatched'}
        run = current_run()
        if run is None:
            return {'status': 'invalid_owner'}
        run.assert_owner(self.owner, self.conversation_id)
        deadline = time.monotonic() + max(0.0, min(float(timeout_seconds),
                                                    run.budget.remaining_seconds))
        while True:
            run.checkpoint()
            try:
                result = future.result(timeout=min(.05, max(0.0, deadline - time.monotonic())))
                break
            except TimeoutError:
                if time.monotonic() >= deadline:
                    return {'status': 'timeout'}
            except JobCancelled:
                raise
            except Exception:
                return {'status': 'failed'}
        if (self.cancel_event is not None and self.cancel_event.is_set() or
                result.get('status') == 'invalid_scope'):
            return {'status': 'discarded'}
        return {**result, 'kind': kind, 'task_id': self.task_id,
                'task_version': self.task_version, 'city': self._specs[kind].city}


def parent_accepts(result: dict, kind: str, task: dict, city: str, *, anchor=None) -> bool:
    """The owning Agent independently checks scope before merging child data."""
    if (not isinstance(result, dict) or result.get('kind') != kind
            or result.get('task_id') != task.get('task_id')
            or result.get('task_version') != task.get('version')
            or result.get('city') != city):
        return False
    if kind == 'hotel':
        from agent.travel.journey import PLACE_SOURCE, _city, _matches_city

        hotels = result.get('data')
        return bool(result.get('status') == 'found' and result.get('source') == PLACE_SOURCE
                    and isinstance(anchor, dict) and isinstance(hotels, list)
                    and 0 < len(hotels) <= 3 and all(
                        isinstance(hotel, dict) and hotel.get('status') == 'verified'
                        and hotel.get('source') == PLACE_SOURCE
                        and hotel.get('search_scope') == 'confirmed_stop_nearby'
                        and hotel.get('anchor_name') == anchor.get('name')
                        and _city(hotel.get('city')) == _city(city)
                        and _matches_city({'adcode': hotel.get('adcode'),
                                           'cityname': hotel.get('city')}, city)
                        and type(hotel.get('straight_line_km')) in (int, float)
                        and 0 <= hotel['straight_line_km'] <= 5 for hotel in hotels))
    if kind == 'reading':
        from agent.travel.reading import search_url

        data = result.get('data')
        return bool(result.get('source') == '公开 RSS 搜索链接'
                    and isinstance(data, dict)
                    and data.get('search_url') == search_url(city)
                    and data.get('status') == result.get('status')
                    and result.get('status') in ('found', 'no_relevant_results', 'unavailable')
                    and isinstance(data.get('results'), list) and len(data['results']) <= 3
                    and (bool(data['results']) == (result.get('status') == 'found'))
                    and all(isinstance(item, dict)
                            and urlsplit(str(item.get('url') or '')).scheme == 'https'
                            and item.get('source') == urlsplit(item['url']).hostname
                            for item in data['results']))
    return False
