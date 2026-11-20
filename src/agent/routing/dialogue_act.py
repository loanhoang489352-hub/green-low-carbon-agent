"""对话动作(dialogue act):这一轮对话正在做什么。

为什么要有它(2026-11-20 线上会话复盘):
  「我们现在在问哪一项」以前只隐含在 `travel_intake.queue[0]` 里,
  路由层看不到 —— 于是关键词快捷分支(位置/知识)会把问卷答案抢走,
  插话一发生 `active_domain` 被清空,问卷就成了孤儿。

把"正在补哪个槽位"提升为状态的一等公民后:
  * 路由层先看对话动作,再考虑关键词快捷分支(取消/换话题仍然优先);
  * 中断之后能知道该把话题接回哪一项;
  * 出行与节能用同一套语义,不再各写各的。
"""
from __future__ import annotations

from typing import Optional

SLOT_FILLING = 'slot_filling'


def slot_filling(domain: str, slot: str, *, question_no: int = 0, attempts: int = 0,
                 asked_at: Optional[str] = None, queue: Optional[list] = None) -> dict:
    """构造一个补槽位动作。"""
    return {
        'kind': SLOT_FILLING,
        'domain': domain,
        'slot': slot,
        'question_no': int(question_no or 0),
        'attempts': int(attempts or 0),
        'asked_at': asked_at,
        'queue': list(queue or []),
    }


def current(state: Optional[dict]) -> dict:
    """当前对话动作(没有补槽位动作时返回空 dict)。"""
    act = (state or {}).get('dialogue_act') or {}
    if not isinstance(act, dict) or act.get('kind') != SLOT_FILLING:
        return {}
    return act


def clear(state: Optional[dict]) -> None:
    """结束补槽位对话。"""
    if isinstance(state, dict):
        state.pop('dialogue_act', None)


def set_slot_filling(state: Optional[dict], domain: str, slot: str, *, attempts: int = 0,
                     asked_at: Optional[str] = None, queue: Optional[list] = None,
                     question_no: int = 0) -> None:
    """写入补槽位动作。"""
    if not isinstance(state, dict):
        return
    state['dialogue_act'] = slot_filling(domain, slot, question_no=question_no,
                                          attempts=attempts, asked_at=asked_at, queue=queue)


__all__ = ['SLOT_FILLING', 'slot_filling', 'current', 'clear', 'set_slot_filling']
