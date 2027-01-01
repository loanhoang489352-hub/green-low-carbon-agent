"""Bounded summaries for a planner that never receives retrieved document text."""
from __future__ import annotations

import re


def document_state(documents, status):
    rows = documents or []
    return {
        'status': status, 'hits': len(rows),
        'verified_current': sum((getattr(row, 'metadata', None) or {}).get(
            'evidence_status') == 'verified_current' for row in rows),
    }


def is_subquery(query, message):
    """Only allow a focused, local search for text from the current input."""
    source = str(message)[:500].strip()
    return (isinstance(query, str) and 2 <= len(query) < len(source)
            and query == query.strip() and query in source and query.isprintable()
            and re.search(r'[\u4e00-\u9fffA-Za-z]', query) is not None
            and source.strip('，。！？,.!? ') != query.strip('，。！？,.!? '))


def merge_documents(primary, secondary, limit=5):
    """Keep the main query first and interleave distinct matches, preserving grades."""
    first = list(primary or [])[:limit]
    second = list(secondary or [])[:limit]
    seen, result = set(), []
    for index in range(max(len(first), len(second))):
        for rows in (first, second):
            if index >= len(rows):
                continue
            item = rows[index]
            key = getattr(item, 'id', None) or getattr(item, 'content', None) or str(item)
            if key not in seen:
                seen.add(key)
                result.append(item)
                if len(result) == limit:
                    return result
    return result


def has_hits(action, evidence):
    if action == 'wiki.read':
        return bool(evidence and evidence.get('enabled') and evidence.get('sources'))
    if action == 'graph.read':
        return bool(evidence and evidence.get('status') == 'ok' and evidence.get('hits'))
    return bool(evidence)
