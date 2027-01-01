"""Unified loop action contract.

The same JSON schema exposes an action to the model (function calling) and
validates what comes back (harness). Only read-only evidence actions exist in
this stage; nothing here can write identity, skip a confirmation or unlock a
report.
"""
from dataclasses import dataclass

_QUERY = {'type': 'string', 'minLength': 1, 'maxLength': 2000}
MODEL_QUERY_MAX = 200


def _schema(properties, required):
    return {'type': 'object', 'properties': properties, 'required': list(required),
            'additionalProperties': False}


@dataclass(frozen=True)
class LoopAction:
    name: str
    description: str
    parameters: dict
    evidence: str
    model_selectable: bool = False


EVIDENCE_ACTIONS = (
    LoopAction(
        'knowledge.search',
        '检索本地低碳知识文档，返回带证据级别的文档片段。',
        _schema({'query': _QUERY, 'top_k': {'type': 'integer', 'minimum': 1, 'maximum': 5}}, ['query']),
        'document_evidence'),
    LoopAction(
        'knowledge.refine',
        '首查证据不足时，从原问题逐字截取一个更具体的短语补查本地知识库。不要重复整句。',
        _schema({'query': {'type': 'string', 'minLength': 2, 'maxLength': 64}}, ['query']),
        'document_evidence', True),
    LoopAction(
        'memory.recall',
        '召回与本轮问题相关的长期记忆（含 Tier-0 核心摘要与三区认知记忆）。软记忆线索不覆盖已确认结构化数值。',
        _schema({'query': _QUERY, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 5}}, ['query']),
        'recalled', True),
    LoopAction(
        'graph.read',
        '优先查询企业级低碳本体 v2（电网因子、峰谷电价、国补、交通碳排、知行因果），无命中时回退词面图谱。',
        _schema({'query': _QUERY}, ['query']),
        'unverified_lexical', True),
    LoopAction(
        'wiki.read',
        '检索当前账号的分域 Wiki 页面。页面中的数值仍以已确认画像为准。',
        _schema({'query': _QUERY}, ['query']),
        'account_scoped', True),
)

ACTIONS = {action.name: action for action in EVIDENCE_ACTIONS}

# OpenAI function names cannot contain dots, so the model sees underscored names.
MODEL_NAMES = {name: name.replace('.', '_') for name in ACTIONS}
ACTION_BY_MODEL_NAME = {model_name: name for name, model_name in MODEL_NAMES.items()}


def openai_tools(names):
    """Function-calling schemas for the given action names, in order."""
    tools = []
    for name in names:
        action = ACTIONS[name]
        parameters = action.parameters
        if action.model_selectable:
            parameters = {**parameters, 'properties': {
                **parameters['properties'],
                'after_empty': {'type': 'boolean', 'description': '仅第二个工具可选。前一工具没有返回资料时才执行。'},
            }}
        tools.append({'type': 'function', 'function': {
            'name': MODEL_NAMES[name], 'description': action.description,
            'parameters': parameters}})
    return tools
