from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from memory.structured import StructuredMemory
from knowledge.obsidian_sync import sync_knowledge_vault


def test_structured_memory_overwrite_isolated_forget_and_procedural_gate(tmp_path):
    store = StructuredMemory(tmp_path / 'memory.db')
    kwargs = dict(user_id='u1', kind='semantic', key='household.family_size',
                  source_ref='conversation:synthetic', source_updated_at='2026-12-11T00:00:00Z', confidence=1.0)
    assert store.upsert(**kwargs, value={'field': 'household.family_size', 'value': 6}) == 1
    newer = {**kwargs, 'source_updated_at': '2026-12-11T01:00:00Z'}
    assert store.upsert(**newer, value={'field': 'household.family_size', 'value': 5}) == 2
    assert store.upsert(**kwargs, value={'field': 'household.family_size', 'value': 6}) == 2
    assert store.recall('u2') == []
    assert store.recall('u1')[0]['value']['value'] == 5
    with pytest.raises(ValueError):
        store.upsert(user_id='u1', kind='procedural', key='rule', value={'step': 'check'},
                     source_ref='conversation:synthetic', source_updated_at='2026-12-11',
                     confidence=1.0, evaluation_ref='unverified-claim')
    assert store.forget('u1', 'semantic', 'household.family_size')
    assert store.recall('u1') == []
    assert store.upsert(**newer, value={'field': 'household.family_size', 'value': 5}) == 3
    assert store.recall('u1') == []
    assert store.upsert(**{**kwargs, 'source_updated_at': '2026-12-11T02:00:00Z'},
                        value={'field': 'household.family_size', 'value': 4}) == 4
    assert store.recall('u1')[0]['value']['value'] == 4


def test_structured_memory_recall_prioritizes_relevant_household_fact(tmp_path):
    store = StructuredMemory(tmp_path / 'memory.db')
    for key, value in (('home_energy_usage.home_size_sqm', 90),
                       ('home_energy_usage.family_size', 5),
                       ('basic_info.region', '北京')):
        store.upsert(user_id='u1', kind='semantic', key=key,
                     value={'field': key, 'value': value}, source_ref='conversation:synthetic',
                     source_updated_at='2026-12-11T00:00:00Z', confidence=1.0)
    assert store.search('u1', '我家房屋面积会影响节能建议吗', limit=1)[0]['memory_key'].endswith('home_size_sqm')
    assert store.search('u2', '房屋面积') == []


def test_full_knowledge_sync_preserves_manual_vault_edit(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'policy').mkdir()
    (source / 'policy' / 'one.md').write_text('# first', encoding='utf-8')
    vault = tmp_path / 'vault'
    (vault / '.obsidian').mkdir(parents=True)
    result = sync_knowledge_vault(vault, source)
    assert result['created'] == 1
    target = vault / 'GreenAgent' / 'KnowledgeBase' / 'policy' / 'one.md'
    assert target.read_text(encoding='utf-8') == '# first'
    (source / 'policy' / 'one.md').write_text('# second', encoding='utf-8')
    assert sync_knowledge_vault(vault, source)['updated'] == 1
    target.write_text('# my edit', encoding='utf-8')
    (source / 'policy' / 'one.md').write_text('# third', encoding='utf-8')
    result = sync_knowledge_vault(vault, source)
    assert result['conflicts'] == ['policy/one.md']
    assert target.read_text(encoding='utf-8') == '# my edit'


def test_knowledge_sources_merge_with_production_precedence(tmp_path):
    workspace, production, vault = (tmp_path / name for name in ('workspace', 'production', 'vault'))
    for root in (workspace, production):
        root.mkdir()
    (vault / '.obsidian').mkdir(parents=True)
    (workspace / 'shared.md').write_text('workspace', encoding='utf-8')
    (workspace / 'extra.md').write_text('extra', encoding='utf-8')
    (production / 'shared.md').write_text('production', encoding='utf-8')
    result = sync_knowledge_vault(vault, [workspace, production])
    assert result['created'] == 2
    assert (vault / 'GreenAgent' / 'KnowledgeBase' / 'shared.md').read_text(encoding='utf-8') == 'production'
    assert sync_knowledge_vault(vault, [workspace, production])['unchanged'] == 2


def test_consolidation_does_not_promote_assistant_prose_to_working_memory():
    from memory.consolidation import MemoryConsolidator
    from memory.working import get_working_memory
    user_id, conversation_id = 'synthetic-memory-owner-20261211', 'synthetic-memory-chat-20261211'
    consolidator = MemoryConsolidator()
    assert consolidator._promote_to_working(user_id, conversation_id,
        [{'role': 'assistant', 'content': 'unverified assistant claim about the user'}]) == 1
    focus = get_working_memory().get(user_id, 'current_focus')
    assert 'unverified assistant claim' not in focus
    assert conversation_id in focus
