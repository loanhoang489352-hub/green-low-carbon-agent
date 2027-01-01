"""Bounded lexical paths. A shared sentence is a retrieval hint, never a fact."""
from __future__ import annotations

import re

PUBLIC_TYPES = frozenset(('concept', 'action', 'transport_mode', 'metric', 'household_device',
                          'resource', 'policy'))


def public_labels(ontology):
    return {term for kind, terms in ontology.labels_by_type().items() if kind in PUBLIC_TYPES
            for term in terms if len(term) >= 2}


def paths_in_document(content, anchors, neighbors, ontology):
    """Validate both ends in one short passage, independently of graph records."""
    allowed = public_labels(ontology)
    left = {a for a in anchors if a in allowed}
    right = {x for x in neighbors if isinstance(x, str) and x in allowed}
    if not left or not right:
        return [], ''
    body = content[:24000].replace('\r\n', '\n')
    if body.startswith('---\n'):
        body = body.partition('\n---\n')[2]
    best = {}
    for raw in re.split(r'[。！？；\n]', body):
        line = raw.strip()
        if not line or '|' in line or line.startswith(('#', 'http', '![')):
            continue
        for a in left:
            pos = line.find(a)
            if pos < 0:
                continue
            for b in right:
                if a in b or b in a:
                    continue
                end = line.find(b)
                if end < 0 or abs(pos-end) > 80:
                    continue
                key = tuple(sorted((a, b)))
                weight = (b not in left, abs(pos-end), a, b)
                if key not in best or weight < best[key][0]:
                    best[key] = (weight, line[max(0,min(pos,end)-60):max(pos,end)+100])
    ordered = sorted(best.values())[:3]
    return ([{'from': a, 'to': b} for (_, _, a, b), _line in ordered],
            ordered[0][1] if ordered else '')


def public_paths(hits):
    """Return only controlled terms plus the document's one-based position."""
    return [dict(document=i, **path) for i, hit in enumerate(hits, 1)
            for path in hit.get('paths', [])][:6]


def graph_excerpt(hit):
    """Keep the same prompt budget, including explicit uncertainty about the path."""
    pairs = hit.get('paths') or []
    relations = hit.get('relations') or []
    if relations:
        lines = [f"{e['from']} → {e['predicate']} → {e['to']}（原句 {e['passage']}）" for e in relations]
        return ('方向性检索线索，关系未核实，禁止据此推断数值或因果。' + '；'.join(lines)
                + '\n' + hit['content'])[:500]
    if not pairs:
        return hit['content'][:500]
    label = '、'.join(p['from'] + '与' + p['to'] for p in pairs)
    excerpt = hit.get('passage', '')
    return (f'文中共现（未经核实，不能推定因果）{label}。相关片段：{excerpt}' +
            ('\n' + hit['content'] if excerpt not in hit['content'][:250] else ''))[:500]

