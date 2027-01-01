"""
记忆整合模块(策略模式)
管理短期记忆到长期记忆的自动整合

策略接口:ConsolidationStrategy
- ThresholdStrategy(默认):轮次 ≥ 10 / 重要性 ≥ 0.6
- AdaptiveStrategy:活跃用户降低阈值(继承自原 AdaptiveConsolidator)
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Dict, Any, Optional, Protocol, runtime_checkable
from datetime import datetime

project_root = Path(__file__).parent.parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root / "src"))

from memory.short_term import ShortTermMemory, get_short_term_memory
from memory.long_term import LongTermMemory


# ---------------------------------------------------------------------------
# 策略接口
# ---------------------------------------------------------------------------


@runtime_checkable
class ConsolidationStrategy(Protocol):
    """整合策略接口

    实现类需提供:
    - should_consolidate(state) -> bool: 是否触发
    - importance_score(message) -> float: 消息重要性评分
    - name -> str: 策略名(用于日志/调试)
    """

    name: str

    def should_consolidate(self, state: Dict[str, Any]) -> bool: ...
    def importance_score(self, message: Dict[str, Any]) -> float: ...


# ---------------------------------------------------------------------------
# 具体策略
# ---------------------------------------------------------------------------


class ThresholdStrategy:
    """阈值策略:轮次 ≥ 10 / 空闲 ≥ 2h / 重要性 ≥ 0.6"""

    name = "threshold"
    MAX_CONVERSATION_TURNS = 10
    MAX_CONVERSATION_IDLE_HOURS = 2
    IMPORTANCE_THRESHOLD = 0.6

    BASE_IMPORTANCE = {
        "action_report": 0.7,
        "feedback": 0.8,
        "interest": 0.6,
        "knowledge_query": 0.5,
        "general": 0.3,
    }

    def should_consolidate(self, state: Dict[str, Any]) -> bool:
        turn_count = state.get("turn_count", 0)
        if turn_count >= self.MAX_CONVERSATION_TURNS:
            return True

        last_activity = state.get("last_activity")
        if last_activity:
            try:
                last = datetime.fromisoformat(last_activity)
                idle_hours = (datetime.now() - last).total_seconds() / 3600
                if idle_hours >= self.MAX_CONVERSATION_IDLE_HOURS:
                    return True
            except (ValueError, TypeError):
                pass

        msg_count = state.get("message_count", 0)
        if msg_count >= self.MAX_CONVERSATION_TURNS * 2:
            return True

        return False

    def importance_score(self, message: Dict[str, Any]) -> float:
        metadata = message.get("metadata", {}) or {}
        intent = metadata.get("intent", "general")
        content = message.get("content", "")
        base = self.BASE_IMPORTANCE.get(intent, 0.3)
        length_factor = min(len(content) / 200, 1.0) * 0.2
        return min(base + length_factor, 1.0)


class AdaptiveStrategy:
    """自适应策略:在 ThresholdStrategy 基础上对活跃用户降低阈值"""

    name = "adaptive"
    ACTIVE_USER_THRESHOLD = 20  # 每日 ≥ 20 条视为活跃

    def __init__(self) -> None:
        self._base = ThresholdStrategy()
        self._user_activity: Dict[str, Dict[str, Any]] = {}

    def should_consolidate(self, state: Dict[str, Any]) -> bool:
        # 基础检查
        if self._base.should_consolidate(state):
            return True

        # 活跃用户降低轮次阈值(除以 2)
        user_id = state.get("user_id")
        if user_id:
            activity = self._user_activity.setdefault(user_id, {"daily_messages": 0})
            if activity["daily_messages"] >= self.ACTIVE_USER_THRESHOLD:
                return state.get("turn_count", 0) >= self._base.MAX_CONVERSATION_TURNS // 2
        return False

    def importance_score(self, message: Dict[str, Any]) -> float:
        return self._base.importance_score(message)

    def record_user_activity(self, user_id: str) -> None:
        activity = self._user_activity.setdefault(user_id, {"daily_messages": 0})
        activity["daily_messages"] += 1
        activity["last_active"] = datetime.now().isoformat()


# ---------------------------------------------------------------------------
# 整合器
# ---------------------------------------------------------------------------


class MemoryConsolidator:
    """记忆整合器(委托给策略)"""

    IMPORTANCE_THRESHOLD = 0.6  # 兼容旧字段

    def __init__(
        self,
        short_term: Optional[ShortTermMemory] = None,
        long_term: Optional[LongTermMemory] = None,
        strategy: Optional[ConsolidationStrategy] = None,
    ) -> None:
        self.short_term = short_term or get_short_term_memory()
        self.long_term = long_term or LongTermMemory()
        self.strategy: ConsolidationStrategy = strategy or ThresholdStrategy()
        self._conversation_metadata: Dict[str, Dict[str, Any]] = {}

    def should_consolidate(self, conversation_id: str) -> bool:
        state = self._build_state(conversation_id)
        return self.strategy.should_consolidate(state)

    def consolidate(self, user_id: str, conversation_id: str) -> int:
        """Project bounded task state to working memory and explicit facts to LTM."""
        if not self.should_consolidate(conversation_id):
            return 0
        messages = self._eligible_history(user_id, conversation_id)
        # 1) 短期 → 工作(P4-H: 把当前会话焦点写到 workspace)
        try:
            self._promote_to_working(user_id, conversation_id, messages)
        except Exception as e:
            import logging

            logging.getLogger(__name__).debug("[consolidation] working promote: %s", e)
        saved = self._store_facts(user_id, conversation_id, messages)
        metadata = self._get_or_create_metadata(conversation_id)
        metadata["last_consolidated"] = datetime.now().isoformat()
        metadata["consolidated_count"] = metadata.get("consolidated_count", 0) + saved
        return saved

    def _eligible_history(self, user_id: str, conversation_id: str) -> list[dict]:
        from memory.codex_memory import get_codex_memory_service
        reader = getattr(self.short_term, 'get_archived_history', None)
        messages = (reader(conversation_id, user_id=user_id)[-100:] if callable(reader) else
                    self.short_term.get_conversation_history(conversation_id, limit=100))
        return get_codex_memory_service().filter_history(user_id, messages)

    def _store_facts(self, user_id: str, conversation_id: str, messages: list[dict]) -> int:
        from memory.codex_memory import get_codex_memory_service
        memory = get_codex_memory_service().hub.structured
        saved = 0
        for fact in self._extract_important_memories(messages, conversation_id):
            try:
                memory.upsert(user_id=user_id, kind='semantic', confidence=1.0, **fact)
                saved += 1
            except ValueError:
                continue
        return saved

    def _summarize_medium_memories(self, user_id, conversation_id, messages) -> int:
        """Legacy hook: unverified model summaries are not durable memory."""
        return 0

    def _promote_to_working(
        self,
        user_id: str,
        conversation_id: str,
        messages: List[Dict[str, Any]],
    ) -> int:
        """Project deterministic task identifiers, never assistant prose, to workspace."""
        try:
            import json
            from agent.routing.demand import DialogueStateStore
            from memory.working import get_working_memory

            wm = get_working_memory()
            state = DialogueStateStore().load(user_id, conversation_id)
            domain = state.get('active_domain')
            task = (state.get('task_envelopes') or {}).get(domain) if domain else None
            focus = {'conversation_id': conversation_id, 'status': 'no_active_task'}
            if (isinstance(task, dict) and task.get('user_id') == str(user_id)
                    and task.get('conversation_id') == str(conversation_id)
                    and task.get('status') == 'active'):
                focus = {'conversation_id': conversation_id, 'task_id': task.get('task_id'),
                         'domain': domain, 'version': task.get('version'), 'status': 'active'}
            wm.delete(user_id, f'conversation_focus:{conversation_id}', agent_name='consolidator')
            wm.set(
                user_id,
                key="current_focus",
                value=json.dumps(focus, ensure_ascii=False, separators=(',', ':')),
                agent_name="consolidator",
                importance=0.7,
                conversation_id=conversation_id,
            )
            return 1
        except Exception:
            return 0

    # 问卷问题的标记:出行/节能的提问都带「（例如 …）」,出行还带固定序号。
    # 紧跟在问卷问题之后的用户消息是**本轮答案**,不是长期事实
    # (2026-11-20 线上会话:「1」「北京南站」这类答案不该被巩固成长期记忆)。
    INTAKE_QUESTION_MARKERS = ('（例如', '这是第')

    def _extract_important_memories(self, messages: List[Dict[str, Any]], conversation_id: str = '') -> List[Dict[str, Any]]:
        from user_profile.conversation_facts import parse_explicit_profile_updates
        from user_profile.domain_mining import extract_domain_facts
        from memory.archive_search import message_digest, source_digest
        important = []
        answered_question = False
        for msg in messages:
            if msg.get("role") != "user":
                content = str(msg.get("content", "") or "")
                answered_question = any(marker in content for marker in self.INTAKE_QUESTION_MARKERS)
                continue
            content = msg.get("content", "")
            metadata = msg.get("metadata") or {}
            if (metadata.get("intake_answer") or metadata.get("demo") or metadata.get("example")
                    or metadata.get("is_example")):
                answered_question = False
                continue
            if answered_question:
                # 这是问卷的答案,只属于本轮任务,不进长期记忆。
                answered_question = False
                continue
            if not content or len(content) < 5:
                continue
            facts = parse_explicit_profile_updates(content)
            stamp = str(msg.get('timestamp') or datetime.now().isoformat())
            source_ref = 'conversation:' + message_digest(conversation_id + ':' + stamp)[:24] + ':' + source_digest(content)
            for section in ('basic_info', 'home_energy_usage'):
                for field, value in (facts.get(section) or {}).items():
                    if isinstance(value, (str, int, float, bool, list)):
                        important.append({'key': section + '.' + field,
                            'value': {'field': section + '.' + field, 'value': value},
                            'source_ref': source_ref, 'source_updated_at': stamp})
            for fact in extract_domain_facts(content):
                field = fact['section'] + '.' + fact['field']
                important.append({'key': field, 'value': {'field': field, 'value': fact['value']},
                                  'source_ref': source_ref, 'source_updated_at': stamp})
        # Newest explicit value wins; the source remains tied to that utterance.
        return list({fact['key']: fact for fact in important}.values())

    def _build_state(self, conversation_id: str) -> Dict[str, Any]:
        md = self._get_or_create_metadata(conversation_id)
        return {
            "conversation_id": conversation_id,
            "turn_count": md.get("turn_count", 0),
            "message_count": md.get("message_count", 0),
            "last_activity": md.get("last_activity"),
        }

    def _get_or_create_metadata(self, conversation_id: str) -> Dict[str, Any]:
        if conversation_id not in self._conversation_metadata:
            now = datetime.now().isoformat()
            self._conversation_metadata[conversation_id] = {
                "turn_count": 0,
                "message_count": 0,
                "first_activity": now,
                "last_activity": now,
            }
        return self._conversation_metadata[conversation_id]

    def update_conversation_activity(self, conversation_id: str) -> None:
        md = self._get_or_create_metadata(conversation_id)
        md["last_activity"] = datetime.now().isoformat()
        md["turn_count"] = md.get("turn_count", 0) + 1

    def update_message_count(self, conversation_id: str, count: int = 1) -> None:
        md = self._get_or_create_metadata(conversation_id)
        md["message_count"] = md.get("message_count", 0) + count

    def set_message_count(self, conversation_id: str, count: int) -> None:
        """P5-G: 覆盖式设置 message_count(用于 scheduler 同步持久 STM 的当前值)。

        与 update_message_count(累加)不同,本方法直接覆盖,避免 STM 持久化后
        scheduler 每次都把累计的 message_count 重复相加导致漂移。
        """
        md = self._get_or_create_metadata(conversation_id)
        md["message_count"] = max(0, int(count))

    def get_consolidation_stats(self, conversation_id: str) -> Dict[str, Any]:
        md = self._get_or_create_metadata(conversation_id)
        return {
            "turn_count": md.get("turn_count", 0),
            "message_count": md.get("message_count", 0),
            "last_consolidated": md.get("last_consolidated"),
            "consolidated_count": md.get("consolidated_count", 0),
            "first_activity": md.get("first_activity"),
            "last_activity": md.get("last_activity"),
            "strategy": self.strategy.name,
        }

    def force_consolidate(self, user_id: str, conversation_id: str) -> int:
        return self._store_facts(user_id, conversation_id, self._eligible_history(user_id, conversation_id))


# ---------------------------------------------------------------------------
# 兼容性别名(旧 API)
# ---------------------------------------------------------------------------


class AdaptiveConsolidator(MemoryConsolidator):
    """旧名兼容,内部使用 AdaptiveStrategy"""

    ACTIVE_USER_THRESHOLD = 20
    SILENT_USER_DAYS = 7

    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("strategy", AdaptiveStrategy())
        super().__init__(*args, **kwargs)
        self._user_activity_cache: Dict[str, Dict[str, Any]] = {}

    def should_consolidate(self, conversation_id: str, user_id: str = None) -> bool:
        state = self._build_state(conversation_id)
        if user_id:
            state["user_id"] = user_id
        return self.strategy.should_consolidate(state)

    def update_user_activity(self, user_id: str) -> None:
        if isinstance(self.strategy, AdaptiveStrategy):
            self.strategy.record_user_activity(user_id)


# ---------------------------------------------------------------------------
# 工厂
# ---------------------------------------------------------------------------

_global_consolidator: Optional[MemoryConsolidator] = None


def get_consolidator(strategy: str = "adaptive") -> MemoryConsolidator:
    """获取全局整合器

    Args:
        strategy: "threshold" | "adaptive"
    """
    global _global_consolidator
    if _global_consolidator is None:
        s: ConsolidationStrategy
        if strategy == "adaptive":
            s = AdaptiveStrategy()
        else:
            s = ThresholdStrategy()
        _global_consolidator = MemoryConsolidator(strategy=s)
    return _global_consolidator


def reset_consolidator() -> None:
    """重置(测试用)"""
    global _global_consolidator
    _global_consolidator = None
