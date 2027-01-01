from pathlib import Path
import json
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from knowledge.neo4j_projection import Neo4jHttp, project_ontology_and_knowledge, project_confirmed_profiles, retrieve_graph_knowledge


class Capture:
    def __init__(self):
        self.calls = []

    def run(self, statement, parameters):
        self.calls.append((statement, parameters))
        return {'results': [], 'errors': []}


def test_projection_preserves_ontology_and_marks_lexical_mentions_unverified(tmp_path):
    (tmp_path / 'basic').mkdir()
    (tmp_path / 'basic' / 'travel.md').write_text('# 公交和步行\n这是候选知识。', encoding='utf-8')
    capture = Capture()
    result = project_ontology_and_knowledge(capture, root=tmp_path)
    assert result['documents'] == 1
    assert result['terms'] > 10 and result['relation_types'] > 5
    assert any(row['name'] == 'reduces' for sql, params in capture.calls
               if 'OntologyRelation' in sql for row in params['rows'])
    assert any('公交' in row['name'] for sql, params in capture.calls
               if 'OntologyTerm' in sql for row in params['rows'])
    assert any('unverified' in sql for sql, _ in capture.calls if 'MENTIONS_CANDIDATE' in sql)
    assert not any('这是候选知识' in str(params) for _, params in capture.calls)


def test_http_rejects_cleartext_remote_credential_target():
    import pytest
    with pytest.raises(ValueError):
        Neo4jHttp(url='http://example.com:7474', database='neo4j', user='neo4j', password='synthetic')


def test_only_confirmed_scoped_profile_facts_enter_graph(tmp_path):
    db_path = tmp_path / 'profiles.db'
    with sqlite3.connect(db_path) as db:
        db.execute('CREATE TABLE user_profiles(user_id TEXT, profile_data TEXT)')
        profile = {'basic_info': {'region': '北京', 'phone': 'synthetic-phone',
                                  '_evidence': {'region': {'source': 'chat_explicit', 'status': 'confirmed'},
                                                'phone': {'source': 'chat_explicit', 'status': 'confirmed'}}},
                   'behavior_profile': {'home_energy_usage': {'home_size_sqm': 90,
                       'monthly_electricity_bill': 300,
                       '_evidence': {'home_size_sqm': {'source': 'chat_explicit', 'status': 'confirmed'},
                                     'monthly_electricity_bill': {'source': 'chat_explicit', 'status': 'estimated'}}}}}
        db.execute('INSERT INTO user_profiles VALUES (?,?)', ('synthetic-user', json.dumps(profile)))
    capture = Capture()
    assert project_confirmed_profiles(capture, path=db_path) == 2
    rows = [row for sql, params in capture.calls if 'HAS_CONFIRMED_FACT' in sql for row in params['rows']]
    assert {row['field'] for row in rows} == {'basic_info.region', 'behavior_profile.home_energy_usage.home_size_sqm'}
    assert all(row['owner_id'] != 'synthetic-user' for row in rows)
    assert all('synthetic-phone' not in str(row) for row in rows)
    assert any('DETACH DELETE' in sql for sql, _ in capture.calls)


def test_graph_retrieval_uses_parameters_and_verified_local_document(tmp_path):
    import hashlib
    path = tmp_path / 'travel.md'
    content = '# 公交\n已归档的公共交通背景。'
    path.write_text(content, encoding='utf-8')
    digest = hashlib.sha256(content.encode()).hexdigest()

    class Graph:
        def __init__(self): self.calls = []
        def run(self, statement, parameters):
            self.calls.append((statement, parameters))
            return {'results': [{'data': [{'row': ['travel.md', '公交背景', digest,
                'verified_historical', ['公交']]}]}]}

    graph = Graph()
    result = retrieve_graph_knowledge('公交出行', root=tmp_path, client=graph)
    assert result['status'] == 'ok' and result['hits'][0]['title'] == '公交背景'
    assert result['hits'][0]['relation_status'] == 'unverified'
    assert graph.calls[0][1] == {'terms': result['query']['terms'], 'limit': 3}
    assert '公交' in graph.calls[0][1]['terms']
    path.write_text('已变化的内容', encoding='utf-8')
    assert retrieve_graph_knowledge('公交出行', root=tmp_path, client=graph)['hits'] == []


def test_graph_retrieval_rejects_path_escape_and_degrades_on_error(tmp_path):
    class Escape:
        def run(self, *_):
            return {'results': [{'data': [{'row': ['../outside.md', '标题', 'x', 'unverified', ['公交']]}]}]}
    class Down:
        def run(self, *_): raise ConnectionError('synthetic')
    assert retrieve_graph_knowledge('公交', root=tmp_path, client=Escape())['hits'] == []
    assert retrieve_graph_knowledge('公交', root=tmp_path, client=Down())['status'] == 'unavailable'
