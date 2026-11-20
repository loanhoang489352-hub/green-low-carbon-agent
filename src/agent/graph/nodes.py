"""
LangGraph 节点定义
定义智能体工作流中的各个处理节点
"""

import sys
from pathlib import Path
from typing import Dict, Any, List
from datetime import datetime

script_path = Path(__file__).resolve()
project_root = script_path.parent.parent.parent.parent  # src/agent/graph/nodes.py → 项目根
sys.path.insert(0, str(project_root / "src"))

try:
    from paths import KNOWLEDGE_BASE_DIR as _KB_DIR
except ImportError:
    _KB_DIR = project_root / "knowledge_base"

from .state import AgentState, IntentType


def _rec_to_dict(r):
    """把 Recommendation 或 dict 序列化为 dict(P4-G)"""
    if isinstance(r, dict):
        return r
    if hasattr(r, "__dataclass_fields__"):
        from dataclasses import asdict

        return asdict(r)
    if hasattr(r, "__dict__"):
        return dict(r.__dict__)
    return r


class AgentNodes:
    """节点工具类，包含所有节点函数"""

    def __init__(self):
        self._intent_recognizer = None
        self._rag_engine = None
        self._profile_manager = None
        self._response_generator = None
        self._recommendation_engine = None
        self._dynamic_updater = None
        self._initialized = False

    def initialize(self):
        """延迟初始化依赖模块"""
        if self._initialized:
            return

        from agent.intent import IntentRecognizer
        from rag.rag_engine import get_rag_engine
        from user_profile.user_profile import UserProfileManager
        from user_profile.dynamic_updater import get_profile_updater
        from user_profile.personalized_recommender import PersonalizedRecommendationEngine
        from agent.response import ResponseGenerator

        self._intent_recognizer = IntentRecognizer()
        self._profile_manager = UserProfileManager()
        self._dynamic_updater = get_profile_updater()
        self._recommendation_engine = PersonalizedRecommendationEngine()
        self._response_generator = ResponseGenerator(use_llm=False)  # 实验特性: LangGraph 分支暂不接 LLM

        try:
            # 统一用 RAGEngine 单例(与 agent.core 同一实例 + 同一 collection),
            # 避免 LangGraph 模式加载第三份 embedding 模型/索引
            self._rag_engine = get_rag_engine()
            if not self._rag_engine.is_enabled:
                self._rag_engine.initialize(str(_KB_DIR))
        except Exception as e:
            print(f"RAG 引擎初始化失败: {e}")
            self._rag_engine = None

        self._initialized = True

    def recognize_intent(self, state: AgentState) -> AgentState:
        """节点1: 意图识别"""
        self.initialize()

        message = state["message"]
        intent_result = self._intent_recognizer.recognize(message)

        # Current input already belongs to graph state. Commit the complete turn
        # in generate_response, so a failed assistant write cannot leave half a turn.

        return {
            "intent": intent_result.intent.value,
            "intent_type": intent_result.intent.value,
            "intent_confidence": intent_result.confidence,
            "metadata": {
                **(state.get("metadata") or {}),
                "entities": intent_result.entities,
                "context": intent_result.context,
                "suggested_response_type": intent_result.suggested_response_type,
            },
        }

    def retrieve_knowledge(self, state: AgentState) -> AgentState:
        """节点2: RAG 知识检索(P4-F.1:基于用户画像软过滤)"""
        self.initialize()

        if not self._rag_engine or not self._rag_engine.is_enabled:
            return {"rag_context": "", "rag_results": [], "knowledge_refs": []}

        message = state["message"]
        intent_type = state.get("intent_type", "")

        # P6.S.10: 意图门控 — 出行/寒暄/反馈等意图跳过 RAG
        NO_RAG_INTENTS = {
            "travel_planning",
            "greeting",
            "question",
            "unknown",
            "feedback",
            "action_report",
            "suggestion_accept",
            "suggestion_reject",
        }
        if intent_type in NO_RAG_INTENTS:
            return {"rag_context": "", "rag_results": [], "knowledge_refs": []}

        # P4-F.1: 基于用户画像构造软过滤信号(region + interests)
        personalization = self._build_personalization_hints(state)

        try:
            raw_results = self._rag_engine.retrieve(
                message,
                top_k=max(8, 3 * 2),  # 多取一些用于软过滤
            )

            # 软重排:region/interests 命中的文档分数加成
            ranked = self._rerank_by_personalization(
                raw_results,
                personalization,
            )

            # 标准化成 dict 格式,方便后续处理
            rag_items = [
                {
                    "id": r.id,
                    "content": r.content,
                    "source": (r.metadata or {}).get("source", "未知来源"),
                    "metadata": r.metadata,
                    "score": r.score,
                }
                for r in ranked[:3]
            ]

            if rag_items:
                context_parts = []
                refs = []
                for item in rag_items:
                    content = item.get("content", "")[:200]
                    source = item.get("source", "未知来源")
                    metadata = item.get("metadata") or {}
                    grade = metadata.get("evidence_status", "unverified")
                    rule = {
                        "verified_current": "可用于事实结论",
                        "verified_historical": "可用于对应历史年份，不代表当前年份",
                        "source_linked": "有来源但有效期未核验，具体数值需谨慎",
                        "unverified": "仅作背景线索，不可据此断言具体数值、政策或标准",
                    }.get(grade, "仅作背景线索")
                    context_parts.append(f"[{source} | 证据:{grade} | 限制:{rule}]\n{content}")
                    refs.append(f"{metadata.get('source_url') or source} (证据:{grade})")

                rag_context = "\n\n---\n\n".join(context_parts)
            else:
                rag_context = ""
                refs = []

            return {"rag_context": rag_context, "rag_results": rag_items, "knowledge_refs": refs}
        except Exception as e:
            return {
                "rag_context": "",
                "rag_results": [],
                "knowledge_refs": [],
                "error": f"知识检索失败: {str(e)}",
            }

    def _build_personalization_hints(self, state: AgentState) -> Dict[str, Any]:
        """根据用户画像构造个性化信号(P4-F.1)

        返回:
        - region: 用户地区
        - interests: 用户兴趣列表
        - 其它可用于软过滤的信号
        """
        try:
            user_id = state.get("user_id", "")
            if not user_id or not self._profile_manager:
                return {}
            profile = self._profile_manager.get_profile(user_id)
            if not profile:
                return {}

            basic = profile.get("basic_info", {}) or {}
            eco = profile.get("eco_profile", {}) or {}
            return {
                "region": basic.get("region") or "全国",
                "interests": list(eco.get("primary_interests") or []),
            }
        except Exception:
            return {}

    def _rerank_by_personalization(
        self,
        results: List[Any],
        hints: Dict[str, Any],
    ) -> List[Any]:
        """基于个性化信号对检索结果软重排(P4-F.1)

        策略:
        - 文档的 category 或 source 路径包含 region → 分数 * 1.3
        - 文档的 category 或 source 包含任一 interest → 分数 * 1.15
        - 累乘后排序,取 top_k
        """
        if not results or not hints:
            return results

        region = (hints.get("region") or "").strip()
        interests = hints.get("interests") or []

        # 地区关键词映射(中→英/拼音),用于软匹配
        region_aliases = self._region_aliases(region)
        # 兴趣关键词映射(代码 ID → 文件名常用关键词)
        interest_keywords: List[str] = []
        for interest in interests:
            interest_keywords.extend(self._interest_keywords(interest))

        def boost(result) -> float:
            meta = getattr(result, "metadata", None) or {}
            category = str(meta.get("category", ""))
            source = str(meta.get("source", ""))
            haystack = f"{category} {source}".lower()
            score = result.score
            if region and region != "全国":
                # 命中任一别名
                if any(alias.lower() in haystack for alias in region_aliases):
                    score *= 1.3
            if interest_keywords:
                if any(kw.lower() in haystack for kw in interest_keywords):
                    score *= 1.15
            return score

        # 直接修改 score 字段,避免新建对象
        for r in results:
            r.score = boost(r)
        return sorted(results, key=lambda r: r.score, reverse=True)

    @staticmethod
    def _region_aliases(region: str) -> List[str]:
        """地区名 → 关键词列表(P4-F.1:软匹配中文/英文文件名)"""
        aliases = [region] if region else []
        mapping = {
            "北京": ["北京", "beijing"],
            "上海": ["上海", "shanghai"],
            "广州": ["广州", "guangzhou"],
            "深圳": ["深圳", "shenzhen"],
            "杭州": ["杭州", "hangzhou"],
            "成都": ["成都", "chengdu"],
            "全国": ["全国", "national", "china"],
        }
        if region in mapping:
            aliases.extend(mapping[region])
        return list({a for a in aliases if a})

    @staticmethod
    def _interest_keywords(interest: str) -> List[str]:
        """兴趣 ID → 关键词列表(用于匹配文档 source/category)"""
        if not interest:
            return []
        mapping = {
            "low_carbon_travel": ["low_carbon_travel", "travel", "出行", "交通", "green_travel"],
            "energy_saving": ["energy_saving", "energy", "用电", "节能", "home_energy"],
            "green_consumption": ["green_consumption", "consumption", "消费"],
            "diet_eco": ["diet_eco", "diet", "饮食", "food"],
            "waste_classification": ["waste_classification", "waste", "垃圾", "分类"],
        }
        if interest in mapping:
            return mapping[interest]
        return [interest]

    def get_user_profile(self, state: AgentState) -> AgentState:
        """节点3: 获取用户画像"""
        self.initialize()

        user_id = state["user_id"]
        profile = {}

        try:
            profile = self._profile_manager.get_profile(user_id)
            if not profile:
                profile = {
                    "user_id": user_id,
                    "knowledge_level": "beginner",
                    "behavior_stage": "precontemplation",
                    "communication_style": "friendly",
                }
        except Exception:
            profile = {
                "user_id": user_id,
                "knowledge_level": "beginner",
                "behavior_stage": "precontemplation",
            }

        return {"profile": profile}

    def update_profile(self, state: AgentState) -> AgentState:
        """节点4: 更新用户画像"""
        self.initialize()

        user_id = state["user_id"]
        message = state["message"]
        intent_type = state.get("intent_type", "")
        profile = state.get("profile", {}) or {}
        entities = (state.get("metadata") or {}).get("entities", []) or []

        try:
            # analyze_message 签名:user_id, message, intent_type, entities=None
            updates = self._dynamic_updater.analyze_message(
                user_id=user_id,
                message=message,
                intent_type=intent_type,
                entities=entities,
            )
            # 把更新写回 profile
            if updates and isinstance(updates, dict):
                self._apply_profile_updates(user_id, profile, updates)

            # P6.D: 画像有更新时清缓存(避免新画像用旧 LLM 响应)
            if updates and isinstance(updates, dict) and updates:
                try:
                    from agent.cache import get_query_cache

                    cleared = get_query_cache().invalidate(user_id)
                    if cleared > 0:
                        import logging

                        logging.getLogger(__name__).info(
                            "[LangGraph] QueryCache.invalidate user=%s cleared=%d (因画像更新)",
                            user_id,
                            cleared,
                        )
                except Exception as e:
                    import logging

                    logging.getLogger(__name__).warning(
                        "[LangGraph] QueryCache.invalidate 异常(非致命): %s", e
                    )

            return {"profile_updates": updates}
        except Exception as e:
            return {"profile_updates": {}, "error": f"画像更新失败: {str(e)}"}

    def _apply_profile_updates(
        self,
        user_id: str,
        profile: Dict[str, Any],
        updates: Dict[str, Any],
    ) -> None:
        """把 analyze_message 的产出写回持久化画像(P4-G)

        analyze_message 返回结构:
        {
            "detected_interests": [(interest_id, score), ...],
            "behavior_indicators": [...],
            "action_reports": [...],
            ...
        }
        """
        try:
            from user_profile.inferred_updates import apply_inferred_learning
            apply_inferred_learning(self._profile_manager, user_id, updates)
            # 行为报告 → 同步到画像图谱(P4-G)
            action_reports = updates.get("action_reports") or []
            new_actions: List[Dict[str, Any]] = []
            for act in action_reports:
                if isinstance(act, dict):
                    new_actions.append(
                        {
                            "action": act.get("action", ""),
                            "carbon_saved": act.get("carbon_saved"),
                            "context": act.get("original_text", act.get("context", "")),
                            "source": act.get("source", "chat_inferred"),
                            "confidence": act.get("confidence", 0.5),
                            "observed_at": act.get("observed_at"),
                        }
                    )
                elif isinstance(act, str):
                    new_actions.append({"action": act, "carbon_saved": None})
            if new_actions:
                def append_actions(current):
                    eco = current.setdefault("eco_profile", {})
                    eco["action_history"] = list(eco.get("action_history") or []) + new_actions
                if not self._profile_manager.mutate_profile(user_id, append_actions):
                    raise RuntimeError("action_history_save_failed")
            latest = self._profile_manager.get_profile(user_id, refresh=True)
            if isinstance(latest, dict):
                profile.clear()
                profile.update(latest)
        except Exception as e:
            import logging

            logging.getLogger(__name__).debug(
                "[update_profile] 画像回写失败(非致命): %s",
                e,
            )

    def generate_recommendations(self, state: AgentState) -> AgentState:
        """节点5: 生成个性化推荐(P4-F.3:静态 + RAG 混合)"""
        self.initialize()

        user_id = state["user_id"]
        profile = state.get("profile", {}) or {}
        intent_type = state.get("intent_type", "")
        rag_results = state.get("rag_results", []) or []

        try:
            static_recs = self._recommendation_engine.generate_recommendations(
                user_profile=profile,
                context={"intent_type": intent_type, "user_id": user_id},
            )
            # P4-F.3: 用 RAG 检索到的本地政策补充推荐
            recommendations = self._recommendation_engine.augment_with_rag(
                static_recommendations=static_recs,
                user_profile=profile,
                rag_results=rag_results,
            )

            suggestions = []
            for r in recommendations[:3]:
                if hasattr(r, "action"):
                    suggestions.append(r.action)
                elif isinstance(r, dict):
                    suggestions.append(r.get("action", ""))

            return {
                "recommendations": [_rec_to_dict(r) for r in recommendations[:5]],
                "suggestions": [s for s in suggestions if s],
            }
        except Exception as e:
            import traceback

            traceback.print_exc()
            return {"recommendations": [], "suggestions": [], "error": f"推荐生成失败: {str(e)}"}

    def generate_response(self, state: AgentState) -> AgentState:
        """节点6: 响应生成(P4-H: 注入 working memory)"""
        self.initialize()

        message = state["message"]
        intent_type = state.get("intent_type", "")
        rag_context = state.get("rag_context", "")
        profile = state.get("profile", {})
        recommendations = state.get("recommendations", [])
        suggestions = state.get("suggestions", [])
        user_id = state.get("user_id", "")

        try:
            from agent.response import ResponseContext
            from user_profile.wiki_context import prepare_wiki_context
            from agent.context_compactor import prepare_history
            from agent.cache.query_cache import build_cache_profile, model_cache_identity
            wiki = prepare_wiki_context(user_id, message, profile)
            history = prepare_history(state.get("messages", []), current_user_message=message)

            context = ResponseContext(
                user_profile=profile,
                conversation_history=history,
                retrieved_knowledge=state.get("rag_results", []),
                recent_memories=state.get("memory_hints", []),
                intent_type=intent_type,
                wiki_context=wiki,
                conversation_id=state.get("conversation_id"),
                user_id=user_id,
            )

            # P4-H: 注入工作记忆到 LLM prompt
            working_memory_text = ""
            try:
                from memory.working import get_working_memory

                wm = get_working_memory()
                working_memory_text = wm.snapshot_for_prompt(
                    user_id, conversation_id=state.get("conversation_id"))
            except Exception:
                pass

            task_state = (state.get("metadata") or {}).get("task_state")
            try:
                from agent.routing import DialogueStateStore, task_prompt_message
                if task_state is None and user_id and state.get("conversation_id"):
                    task_state = DialogueStateStore().load(user_id, state["conversation_id"])
                task_context = task_prompt_message(
                    task_state or {}, (task_state or {}).get("active_domain", ""),
                    user_id=user_id, conversation_id=state.get("conversation_id"))
                context.task_context = task_context
            except Exception:
                pass

            cache_profile = build_cache_profile(profile, history=history,
                task_state=task_state,
                model=model_cache_identity(user_id), conversation_id=state.get("conversation_id"),
                wiki_fingerprint=wiki.get("fingerprint", ""), rag_context=rag_context,
                working_memory=working_memory_text)

            # P6.D: Query Cache 命中时复用 message + suggestions,跳过 LLM 调用
            # 后续 rag_context 拼接、STM 写入、consolidation 仍跑(因画像变)
            cached_response = None
            try:
                from agent.cache import get_query_cache

                cached_response = get_query_cache().get(message, user_id, cache_profile)
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning(
                    "[LangGraph] QueryCache.get 异常(非致命): %s", e
                )

            if cached_response:
                response_text = cached_response["message"]
                final_suggestions = cached_response.get("suggestions", []) or suggestions or []
            else:
                if (
                    self._response_generator
                    and self._response_generator._use_llm
                ):
                    # 走 LLM 路径,带 working memory
                    response_text = self._response_generator.generate_with_llm(
                        user_input=message,
                        context=context,
                        rag_context=rag_context,
                        working_memory=working_memory_text,
                    )
                    response = {"message": response_text, "suggestions": suggestions or []}
                else:
                    response = self._response_generator.generate_response(
                        user_input=message, context=context
                    )
                    response_text = response.get("message", "")

                final_suggestions = suggestions or response.get("suggestions", [])

                # 写缓存(失败非致命)
                try:
                    from agent.cache import get_query_cache

                    get_query_cache().set(
                        message,
                        user_id,
                        cache_profile,
                        response_text,
                        final_suggestions,
                    )
                except Exception as e:
                    import logging

                    logging.getLogger(__name__).warning(
                        "[LangGraph] QueryCache.set 异常(非致命): %s", e
                    )

            # 兼容旧逻辑用的 response dict
            response = {"message": response_text, "suggestions": final_suggestions}

            response_text = response.get("message", "")
            if rag_context and intent_type == "knowledge_query":
                response_text += f"\n\n[KB] 参考资料：\n{rag_context[:300]}..."

            # Commit both roles together, including standalone LangGraph calls.
            saved = False
            from agent.conversation_commit import conversation_writes_deferred
            deferred = conversation_writes_deferred(user_id, state.get("conversation_id", ""))
            try:
                from memory.short_term import get_short_term_memory

                stm = get_short_term_memory()
                saved = not deferred and stm.add_messages(state.get("conversation_id", ""), [
                    {"role": "user", "content": message, "metadata": {"intent": intent_type}},
                    {"role": "assistant", "content": response_text, "metadata": {"intent": intent_type}},
                ], user_id=user_id)
            except Exception:
                pass

            # P4-B.1: 触发短→长整合(节点出口)
            try:
                from memory.consolidation import get_consolidator

                consolidator = get_consolidator()
                conv_id = state.get("conversation_id", "")
                user_id = state.get("user_id", "")
                consolidator.update_conversation_activity(conv_id)
                consolidator.update_message_count(conv_id, count=2)
                consolidator.consolidate(user_id, conv_id)
            except Exception:
                pass

            return {
                "response_message": response_text,
                "personalization_info": {**(state.get("personalization_info") or {}),
                    "conversation_commit": {"status": "deferred" if deferred else "saved" if saved else "failed", "saved": bool(saved)}},
                "suggestions": suggestions or response.get("suggestions", []),
                "messages": [
                    {
                        "role": "assistant",
                        "content": response_text,
                        "timestamp": datetime.now().isoformat(),
                    }
                ],
            }
        except Exception as e:
            import traceback

            traceback.print_exc()
            return {
                "response_message": f"抱歉，生成响应时出现错误: {str(e)}",
                "error": f"响应生成失败: {str(e)}",
            }

    def handle_error(self, state: AgentState) -> AgentState:
        """错误处理节点"""
        error = state.get("error", "未知错误")
        return {
            "response_message": f"处理过程中遇到问题: {error}",
            "turn_count": state.get("turn_count", 0) + 1,
        }

    def should_use_rag(self, state: AgentState) -> str:
        """条件边: 是否使用 RAG"""
        intent_type = state.get("intent_type", "")
        if intent_type in [IntentType.KNOWLEDGE_QUERY.value, IntentType.ADVICE_REQUEST.value]:
            return "use_rag"
        return "skip_rag"

    def should_update_profile(self, state: AgentState) -> str:
        """条件边: 是否更新画像"""
        intent_type = state.get("intent_type", "")
        if intent_type in [IntentType.ACTION_REPORT.value, IntentType.FEEDBACK.value]:
            return "update_profile"
        return "skip_update"

    def should_recommend(self, state: AgentState) -> str:
        """条件边: 是否生成推荐"""
        intent_type = state.get("intent_type", "")
        if intent_type in [IntentType.ADVICE_REQUEST.value, IntentType.GREETING.value]:
            return "generate_recommendation"
        return "skip_recommendation"


_nodes_instance = None


def get_nodes() -> AgentNodes:
    """获取节点实例（单例）"""
    global _nodes_instance
    if _nodes_instance is None:
        _nodes_instance = AgentNodes()
    return _nodes_instance


def recognize_intent(state: AgentState) -> AgentState:
    """意图识别节点"""
    return get_nodes().recognize_intent(state)


def retrieve_knowledge(state: AgentState) -> AgentState:
    """RAG 知识检索节点"""
    return get_nodes().retrieve_knowledge(state)


def get_user_profile(state: AgentState) -> AgentState:
    """获取用户画像节点"""
    return get_nodes().get_user_profile(state)


def update_profile(state: AgentState) -> AgentState:
    """更新用户画像节点"""
    return get_nodes().update_profile(state)


def generate_recommendations(state: AgentState) -> AgentState:
    """生成推荐节点"""
    return get_nodes().generate_recommendations(state)


def generate_response(state: AgentState) -> AgentState:
    """响应生成节点"""
    return get_nodes().generate_response(state)


def handle_error(state: AgentState) -> AgentState:
    """错误处理节点"""
    return get_nodes().handle_error(state)
