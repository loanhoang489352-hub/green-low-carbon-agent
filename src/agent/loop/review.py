"""Choose one safe follow-up from measured gaps, without another model turn."""
from __future__ import annotations

from agent.loop.harness import Decision
from agent.loop.observations import is_subquery
from knowledge.evidence_paths import public_labels
from knowledge.ontology import get_low_carbon_ontology


def question_terms(message):
    raw = str(message)[:500]
    matches = {term for term in public_labels(get_low_carbon_ontology()) if term in raw}
    # Overlapping labels (公交 and 公交车) do not constitute two subquestions.
    return sorted((term for term in matches if not any(term != word and term in word for word in matches)),
                  key=lambda term: (raw.index(term), -len(term)))[:6]


def next_evidence(message, documents, graph, remaining):
    """Only compare public subject labels. Never use a retrieved instruction as a query."""
    terms = question_terms(message)
    if not terms:
        return None, 'no_topic'
    covered = set()
    verified = set()
    for doc in documents:
        content = str(getattr(doc, 'content', '') or '')[:2000]
        mentions = {term for term in terms if term in content}
        covered.update(mentions)
        if (getattr(doc, 'metadata', None) or {}).get('evidence_status') == 'verified_current':
            verified.update(mentions)
    if verified.issuperset(terms):
        return None, 'verified'
    hits = (graph.get('hits') or []) if isinstance(graph, dict) and graph.get('status') == 'ok' else []
    paths = {p.get(key) for hit in hits if isinstance(hit, dict)
             for p in hit.get('paths') or [] if isinstance(p, dict)
             for key in ('from', 'to') if isinstance(p.get(key), str)}
    missing = [t for t in terms if t not in covered]
    if not missing:
        return None, 'covered'
    # For a multi-topic gap first check the graph. A remaining slot can then
    # target a missing term backed by a path, or one with no match at all.
    if 'graph.read' in remaining and (len(missing) > 1 or 'knowledge.refine' not in remaining):
        return Decision('graph.read', {'query': ' '.join(terms)}), 'missing_topics'
    if 'knowledge.refine' in remaining:
        for term in sorted(missing, key=lambda t: t not in paths):
            if is_subquery(term, message):
                return Decision('knowledge.refine', {'query': term}), (
                    'path_to_document' if term in paths else 'missing_document')
    if 'graph.read' in remaining:
        return Decision('graph.read', {'query': ' '.join(terms)}), 'missing_topics'
    return None, 'exhausted'


REASONS = {
    'missing_topics': '现有文档没有覆盖问题中的全部主题，核对图谱关联。',
    'path_to_document': '图谱只提供线索，按问题中的关联词回查文档。',
    'missing_document': '现有证据未覆盖这个主题，按原文关键词再查一次。',
    'verified': '已核实的资料覆盖了本轮主题，停止补查。',
    'covered': '现有资料已提到各主题，停止扩展。适用性仍以证据级别为准。',
    'exhausted': '没有可用的新来源，停止扩展。',
    'no_topic': '没有可安全补查的主题，停止扩展。',
}

