"""Local Neo4j 5 ontology and knowledge-document projection.

Cypher uses fixed statements and parameters. Lexical document mentions are
labelled candidates; they are not promoted to verified domain relationships.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from knowledge.ontology import get_low_carbon_ontology
from knowledge.evidence_paths import paths_in_document, public_paths
from knowledge.semantic_edges import VERSION, project_semantics, validate_edges
from paths import KNOWLEDGE_BASE_DIR, USER_PROFILES_DB

log = logging.getLogger(__name__)


class Neo4jHttp:
    def __init__(self, *, url: str, database: str, user: str, password: str, timeout: float = 8):
        parsed = urlsplit(url)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.scheme == 'http' and parsed.hostname not in ('localhost', '127.0.0.1', '::1')
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', database)
                or not user or not password):
            raise ValueError('invalid Neo4j connection configuration')
        self.endpoint = url.rstrip('/') + '/db/' + quote(database) + '/tx/commit'
        self.auth = 'Basic ' + base64.b64encode((user + ':' + password).encode()).decode()
        self.timeout = max(.2, min(float(timeout), 8.0))

    def run(self, statement: str, parameters: dict) -> dict:
        payload = json.dumps({'statements': [{'statement': statement,
                                             'parameters': parameters}]}, ensure_ascii=False).encode()
        req = Request(self.endpoint, data=payload, method='POST', headers={
            'Authorization': self.auth, 'Content-Type': 'application/json',
            'Accept': 'application/json'})
        with urlopen(req, timeout=self.timeout) as response:
            result = json.load(response)
        if result.get('errors'):
            raise RuntimeError('Neo4j rejected projection: ' + str(result['errors'][0].get('code', 'unknown')))
        return result


_GRAPH_SEARCH = '''MATCH (d:KnowledgeDocument)-[m:MENTIONS_CANDIDATE]->(t:OntologyTerm)
WHERE t.name IN $terms AND m.status='unverified'
  AND d.ontology_version=m.ontology_version AND m.ontology_version=t.ontology_version
OPTIONAL MATCH (t)-[e:SEMANTIC_CANDIDATE]-(u:OntologyTerm)
WHERE e.document_id=d.id AND e.content_hash=d.content_hash AND e.status='unverified'
  AND e.managed_by=''' + "'" + VERSION + "'" + ''' AND e.ontology_version=d.ontology_version
  AND u.ontology_version=d.ontology_version
WITH d, collect(DISTINCT t.name) AS matched_terms,
     collect(DISTINCT CASE WHEN e IS NOT NULL THEN
        [startNode(e).key, e.kind, endNode(e).key, e.fingerprint] END)[..32] AS edges
ORDER BY size(matched_terms) DESC, size(edges) DESC, d.title, d.path
WITH collect({doc:d, names:matched_terms, edges:edges}) AS ranked
UNWIND (ranked[..($limit * 2)] +
        [term IN $terms | head([item IN ranked WHERE term IN item.names])]) AS candidate
WITH DISTINCT candidate.doc AS d, candidate.names AS matched_terms, candidate.edges AS edges WHERE d IS NOT NULL
OPTIONAL MATCH (d)-[r:MENTIONS_CANDIDATE]->(related:OntologyTerm)
WHERE r.status='unverified' AND d.ontology_version=r.ontology_version
  AND related.ontology_version=d.ontology_version
WITH d, matched_terms, edges, collect(DISTINCT related.name)[..80] AS neighbors
RETURN d.path AS path, d.title AS title, d.content_hash AS content_hash,
       d.evidence_status AS evidence_status, matched_terms, neighbors, d.ontology_version AS version, edges
ORDER BY size(matched_terms) DESC, title, path'''


_NEO4J_UNREACHABLE_UNTIL: float = 0.0
_NEO4J_COOLDOWN_SECONDS: float = 180.0
_GRAPH_TTL_CACHE: dict[tuple, tuple[float, dict]] = {}
_GRAPH_CACHE_TTL_SECONDS: float = 300.0


def reset_graph_retrieval_cache() -> None:
    """Clear Neo4j unreachable cooldown and read TTL cache (for isolated tests)."""
    global _NEO4J_UNREACHABLE_UNTIL
    _NEO4J_UNREACHABLE_UNTIL = 0.0
    _GRAPH_TTL_CACHE.clear()


def retrieve_graph_knowledge(query: str, *, root: Path = KNOWLEDGE_BASE_DIR,
                             client: Neo4jHttp | None = None, limit: int = 3) -> dict:
    """Read bounded lexical graph candidates and verify their local documents."""
    global _NEO4J_UNREACHABLE_UNTIL
    import time
    from copy import deepcopy
    ontology = get_low_carbon_ontology()
    names = sorted({name for group in ontology.labels_by_type().values() for name in group
                    if len(name) >= 2 and name in str(query or '')}, key=lambda term: (-len(term), term))[:6]
    public_query = {'terms': names, 'limit': max(1, min(int(limit), 3)),
                    'relation': 'MENTIONS_CANDIDATE'}
    if not names:
        return {'status': 'no_terms', 'query': public_query, 'hits': []}
    use_default_client = client is None
    cache_key = (tuple(names), public_query['limit'], str(Path(root).resolve()))
    now_mono = time.monotonic()
    if use_default_client:
        if now_mono < _NEO4J_UNREACHABLE_UNTIL:
            return {'status': 'unavailable', 'query': public_query, 'hits': []}
        cached = _GRAPH_TTL_CACHE.get(cache_key)
        if cached and (now_mono - cached[0]) <= _GRAPH_CACHE_TTL_SECONDS:
            return deepcopy(cached[1])
    if client is None:
        user = os.environ.get('NEO4J_USER', '').strip()
        password = os.environ.get('NEO4J_PASSWORD', '')
        if not user or not password:
            return {'status': 'not_configured', 'query': public_query, 'hits': []}
        client = Neo4jHttp(url=os.environ.get('NEO4J_HTTP_URL', 'http://127.0.0.1:7474'),
                           database=os.environ.get('NEO4J_DATABASE', 'neo4j'),
                           user=user, password=password, timeout=3.0)
    try:
        payload = client.run(_GRAPH_SEARCH, {'terms': names, 'limit': public_query['limit']})
        records = (payload.get('results') or [{}])[0].get('data') or []
        root = Path(root).resolve()
        hits = []
        seen = set()
        for record in records[:public_query['limit'] * 2 + len(names)]:
            row = record.get('row') or []
            if (not isinstance(row, list) or len(row) not in (5, 7, 8)
                    or not isinstance(row[0], str) or not isinstance(row[2], str)
                    or not isinstance(row[4], list)
                    or len(row) >= 7 and (row[6] != ontology.version or not isinstance(row[5], list))):
                continue
            relative = Path(row[0])
            if relative.is_absolute() or '..' in relative.parts or relative.suffix.lower() != '.md':
                continue
            if (root / relative).is_symlink():
                continue
            path = (root / relative).resolve()
            if not path.is_relative_to(root) or not path.is_file() or path.is_symlink():
                continue
            content = path.read_text(encoding='utf-8', errors='replace')
            if hashlib.sha256(content.encode('utf-8')).hexdigest() != row[2]:
                continue
            anchors = sorted(set(names).intersection(n for n in row[4][:80] if isinstance(n, str) and n in content))
            if not anchors or row[2] in seen:
                continue
            seen.add(row[2])
            paths, passage = paths_in_document(content, anchors, row[5][:80] if len(row) >= 7 else [], ontology)
            edges = validate_edges(content, ontology, anchors, row[7]) if len(row) == 8 else []
            hits.append({'title': str(row[1] or path.stem)[:160], 'path': relative.as_posix(),
                         'matched_terms': anchors, 'paths': paths, 'passage': passage, 'relations': edges,
                         'evidence_status': str(row[3] or 'unverified')[:40],
                         'relation_status': 'unverified', 'content': content[:900]})
        # Cover both sides of a comparison before repeating a popular topic.
        pool, hits, uncovered = hits, [], set(names)
        while pool and len(hits) < public_query['limit']:
            best = max(pool, key=lambda h: (len(uncovered.intersection(h['matched_terms'])),
                                            len(h['relations']), len(h['matched_terms']), len(h['paths'])))
            hits.append(best)
            pool.remove(best)
            uncovered.difference_update(best['matched_terms'])
        public_query['paths'] = public_paths(hits)
        public_query['relations'] = [
            dict(document=i, **{k:v for k,v in edge.items() if k != 'passage'})
            for i,hit in enumerate(hits,1) for edge in hit['relations']][:6]
        res = {'status': 'ok', 'query': public_query, 'hits': hits}
        if use_default_client:
            if len(_GRAPH_TTL_CACHE) >= 128:
                _GRAPH_TTL_CACHE.pop(next(iter(_GRAPH_TTL_CACHE)))
            _GRAPH_TTL_CACHE[cache_key] = (time.monotonic(), deepcopy(res))
        return res
    except Exception as error:
        if use_default_client:
            _NEO4J_UNREACHABLE_UNTIL = time.monotonic() + _NEO4J_COOLDOWN_SECONDS
        log.warning('neo4j_retrieval_failed: %s', type(error).__name__)
        return {'status': 'unavailable', 'query': public_query, 'hits': []}


_TERMS = '''UNWIND $rows AS row
MERGE (t:OntologyTerm {key: row.key})
SET t.name=row.name, t.entity_type=row.entity_type, t.ontology_version=$version
MERGE (k:OntologyType {name: row.entity_type})
MERGE (t)-[:INSTANCE_OF]->(k)'''

_RELATIONS = '''UNWIND $rows AS row
MERGE (r:OntologyRelation {name: row.name})
SET r.domain_types=row.domain_types, r.range_types=row.range_types,
    r.ontology_version=$version'''

_DOCUMENTS = '''UNWIND $rows AS row
MERGE (d:KnowledgeDocument {id: row.id})
SET d.path=row.path, d.title=row.title, d.category=row.category,
    d.content_hash=row.content_hash, d.source_url=row.source_url,
    d.evidence_status=row.evidence_status, d.ontology_version=$version
MERGE (c:KnowledgeCategory {name: row.category})
MERGE (d)-[:IN_CATEGORY]->(c)'''

_MENTIONS = '''UNWIND $rows AS row
MATCH (d:KnowledgeDocument {id: row.document_id})
MATCH (t:OntologyTerm {key: row.term_key})
MERGE (d)-[r:MENTIONS_CANDIDATE]->(t)
SET r.method='exact_lexical', r.status='unverified', r.ontology_version=$version'''

_PROFILE_FACTS = '''UNWIND $rows AS row
MERGE (u:ProfileSubject {id: row.owner_id})
SET u.managed_by='green-agent', u.managed_scope=row.managed_scope
MERGE (f:ProfileFact {id: row.id})
SET f.owner_id=row.owner_id, f.field=row.field, f.value_json=row.value_json,
    f.source=row.source, f.confirmed_at=row.confirmed_at,
    f.managed_by='green-agent', f.managed_scope=row.managed_scope,
    f.evidence_status='confirmed'
MERGE (u)-[:HAS_CONFIRMED_FACT]->(f)'''

_PRUNE_PROFILE_FACTS = '''MATCH (f:ProfileFact {managed_by:'green-agent',managed_scope:$scope})
WHERE NOT f.id IN $ids DETACH DELETE f'''

_PRUNE_LEGACY_PROFILE_FACTS = '''MATCH (f:ProfileFact {managed_by:'green-agent'})
WHERE f.managed_scope IS NULL DETACH DELETE f'''

_ALLOWED_PROFILE_FIELDS = {
    'basic_info': frozenset({'age_group', 'region', 'region_category', 'family_type'}),
    'behavior_profile.home_energy_usage': frozenset({
        'family_size', 'home_size_sqm', 'monthly_electricity_bill',
        'monthly_water_bill', 'monthly_gas_bill', 'appliances', 'uses_gas',
        'ac_temp_setting', 'water_price_per_m3', 'shower_flow_lpm',
        'showers_per_person_week', 'excluded_actions'}),
    'behavior_profile.travel_habits': frozenset({'commute_mode', 'commute_distance_km'}),
}


def _confirmed_profile_rows(path: Path) -> list[dict]:
    """Project explicit, current, non-identifying facts only; never raw dialogue."""
    if not path.is_file():
        return []
    rows = []
    scope = hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]
    with sqlite3.connect(f'file:{path.as_posix()}?mode=ro', uri=True, timeout=5) as db:
        for user_id, payload in db.execute('SELECT user_id,profile_data FROM user_profiles'):
            try:
                profile = json.loads(payload)
            except (TypeError, ValueError):
                continue
            if not isinstance(profile, dict) or not user_id or user_id == 'anonymous':
                continue
            owner = hashlib.sha256((scope + ':' + str(user_id)).encode()).hexdigest()
            behavior = profile.get('behavior_profile') or {}
            if not isinstance(behavior, dict):
                behavior = {}
            for prefix, section in (
                ('basic_info', profile.get('basic_info')),
                ('behavior_profile.home_energy_usage', behavior.get('home_energy_usage')),
                ('behavior_profile.travel_habits', behavior.get('travel_habits')),
            ):
                if not isinstance(section, dict):
                    continue
                evidence = section.get('_evidence') or {}
                if not isinstance(evidence, dict):
                    continue
                for field, proof in evidence.items():
                    if (field not in _ALLOWED_PROFILE_FIELDS[prefix]
                            or not isinstance(proof, dict) or proof.get('status') != 'confirmed'
                            or proof.get('source') not in ('chat_explicit', 'user_form')
                            or proof.get('estimated') or field not in section):
                        continue
                    value = section[field]
                    if not isinstance(value, (str, int, float, bool, list)) or value in ('', None):
                        continue
                    if isinstance(value, list) and (len(value) > 30 or any(
                            not isinstance(item, str) or len(item) > 64 for item in value)):
                        continue
                    try:
                        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
                    except ValueError:
                        continue
                    if len(encoded.encode()) > 512:
                        continue
                    key = prefix + '.' + str(field)
                    rows.append({'id': hashlib.sha256((owner + ':' + key).encode()).hexdigest(),
                                 'owner_id': owner, 'managed_scope': scope,
                                 'field': key, 'value_json': encoded,
                                 'source': proof['source'], 'confirmed_at': str(proof.get('confirmed_at') or '')[:40]})
    return rows


def project_confirmed_profiles(client: Neo4jHttp, *, path: Path = USER_PROFILES_DB) -> int:
    if not path.is_file():
        return 0
    rows = _confirmed_profile_rows(path)
    scope = hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]
    for index in range(0, len(rows), 50):
        client.run(_PROFILE_FACTS, {'rows': rows[index:index + 50]})
    # This label is managed by this projector only. Reconcile deleted/forgotten
    # facts after a complete successful read and all upserts.
    client.run(_PRUNE_PROFILE_FACTS, {'scope': scope, 'ids': [row['id'] for row in rows]})
    client.run(_PRUNE_LEGACY_PROFILE_FACTS, {})
    return len(rows)


_PRUNE_STALE_DOCS = '''MATCH (d:KnowledgeDocument)
WHERE d.ontology_version = $version AND NOT d.id IN $ids
DETACH DELETE d'''


def _documents(root: Path, terms: list[dict]):
    from knowledge.storage_router import classify_document

    docs, mentions = [], []
    for path in sorted(root.rglob('*.md')):
        if path.is_symlink():
            continue
        rel = path.relative_to(root).as_posix()
        if any(part in ('_quarantine', '_versions') for part in path.relative_to(root).parts):
            continue
        content = path.read_text(encoding='utf-8', errors='replace')
        routing = classify_document(rel, content)
        if routing.is_noisy_dump:
            continue
        digest = hashlib.sha256(content.encode('utf-8')).hexdigest()
        header = content.split('---', 2)[1] if content.startswith('---\n') and content.count('---') >= 2 else ''
        def field(name):
            hit = re.search(r'(?m)^' + re.escape(name) + r':\s*(.*)$', header)
            return hit.group(1).strip().strip('"\'')[:300] if hit else ''
        docs.append({'id': hashlib.sha256(rel.encode()).hexdigest()[:24], 'path': rel,
                     'title': field('title') or path.stem[:160],
                     'category': field('category') or path.parent.name[:80],
                     'storage_class': routing.storage_class,
                     'source_url': field('source_url') or field('source'),
                     'evidence_status': field('evidence_status') or 'unverified',
                     'content_hash': digest})
        for term in terms:
            if term['name'] in content:
                mentions.append({'document_id': docs[-1]['id'], 'term_key': term['key']})
    return docs, mentions


def project_ontology_and_knowledge(client: Neo4jHttp, *, root: Path = KNOWLEDGE_BASE_DIR) -> dict:
    ontology = get_low_carbon_ontology()
    terms = [{'key': kind + ':' + name, 'entity_type': kind, 'name': name}
             for kind, names in ontology.labels_by_type().items() for name in names]
    relations = [{'name': name, 'domain_types': list(spec.get('domain') or []),
                  'range_types': list(spec.get('range') or [])}
                 for name, spec in ontology.relation_types.items()]
    docs, mentions = _documents(Path(root), terms)
    for rows, statement in ((terms, _TERMS), (relations, _RELATIONS),
                            (docs, _DOCUMENTS), (mentions, _MENTIONS)):
        for index in range(0, len(rows), 50):
            client.run(statement, {'rows': rows[index:index + 50], 'version': ontology.version})
    client.run(_PRUNE_STALE_DOCS, {'version': ontology.version, 'ids': [d['id'] for d in docs]})
    return {'terms': len(terms), 'relation_types': len(relations),
            'semantic_candidates': project_semantics(client, Path(root), docs, ontology),
            'documents': len(docs), 'candidate_mentions': len(mentions),
            'ontology_version': ontology.version}


def sync_configured_neo4j() -> dict:
    user = os.environ.get('NEO4J_USER', '').strip()
    password = os.environ.get('NEO4J_PASSWORD', '')
    if not user or not password:
        return {'status': 'not_configured'}
    try:
        from knowledge.enterprise_ontology import project_enterprise_ontology

        client = Neo4jHttp(url=os.environ.get('NEO4J_HTTP_URL', 'http://127.0.0.1:7474'),
                           database=os.environ.get('NEO4J_DATABASE', 'neo4j'),
                           user=user, password=password)
        summary = project_ontology_and_knowledge(client)
        summary.update(project_enterprise_ontology(client))
        summary['confirmed_profile_facts'] = project_confirmed_profiles(client)
        return {'status': 'ok', **summary}
    except Exception as error:
        log.warning('neo4j_projection_failed: %s', type(error).__name__)
        return {'status': 'failed', 'error_type': type(error).__name__}
