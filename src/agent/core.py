"""
智能体核心引擎
整合意图识别、知识检索、RAG、记忆管理和响应生成
支持增强的用户画像和个性化推荐
"""

# P5-F: 模块级 logger
try:
    from observability import get_logger

    _logger = get_logger("agent.core")
except Exception:
    import logging

    _logger = logging.getLogger("agent.core")

# 别名(兼容历史代码使用 _log)
_log = _logger

# Windows UTF-8 encoding setup
import sys
import json

# Windows UTF-8 encoding setup - Only if not already wrapped (avoid duplicate wrapping)
if sys.platform == "win32":
    import io

    if not isinstance(sys.stdout, io.TextIOWrapper) or sys.stdout.encoding != "utf-8":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

import uuid
import os
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

script_path = Path(__file__).resolve()
src_path = script_path.parent.parent
project_root = script_path.parent.parent.parent

if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

from agent.routing.turn_lock import serialized_user_turn
from agent.commands import idempotent_agent_command
from agent.run_context import (
    scoped_agent_run, bind_run_conversation, bind_run_journal, checkpoint_current_run,
    admit_model, admit_tool, current_run,
)

_imported_modules = {}


def _get_module(name):
    if name not in _imported_modules:
        if name == "intent":
            from agent.intent import IntentRecognizer, IntentType, IntentResult

            _imported_modules[name] = (IntentRecognizer, IntentType, IntentResult)
        elif name == "response":
            from agent.response import ResponseGenerator, ResponseContext

            _imported_modules[name] = (ResponseGenerator, ResponseContext)
        elif name == "knowledge":
            from knowledge.manager import KnowledgeManager

            _imported_modules[name] = KnowledgeManager
        elif name == "memory":
            from memory.short_term import ShortTermMemory
            from memory.long_term import LongTermMemory

            _imported_modules[name] = (ShortTermMemory, LongTermMemory)
        elif name == "profile":
            from user_profile.user_profile import UserProfileManager
            from user_profile.dynamic_updater import get_profile_updater
            from user_profile.personalized_recommender import PersonalizedRecommendationEngine

            _imported_modules[name] = (
                UserProfileManager,
                get_profile_updater,
                PersonalizedRecommendationEngine,
            )
        elif name == "helpers":
            from utils.helpers import create_response_structure, get_current_datetime

            _imported_modules[name] = (create_response_structure, get_current_datetime)
        elif name == "tools":
            # P6.S.3: 工具集(TravelPlanningTool 等)懒加载
            from agent.tools.extended import TravelPlanningTool

            _imported_modules[name] = TravelPlanningTool
    return _imported_modules.get(name)


@dataclass
class AgentResponse:
    """智能体响应"""

    message: str
    conversation_id: str
    intent: str
    suggestions: List[str] = field(default_factory=list)
    knowledge_refs: List[str] = field(default_factory=list)
    memory_hints: List[str] = field(default_factory=list)
    profile_updates: Dict = field(default_factory=dict)
    timestamp: str = ""
    personalization_info: Dict = field(default_factory=dict)
    tool_result: Optional[Dict] = None  # P6.S.3: 工具调用结果(地图+天气+碳排)
    trace: List[Dict] = field(default_factory=list)  # 节点透明度:执行轨迹(意图/RAG/记忆/LLM/工具/skill)


@dataclass
class EnhancedAgentResponse(AgentResponse):
    """增强版智能体响应"""

    rag_context: str = ""
    personalization_info: Dict = field(default_factory=dict)
    recommendations: List[Dict] = field(default_factory=list)


# 出行澄清各槽位的中文名(回复里回显"我记下了什么",见 _handle_travel_intake)。
_SLOT_LABELS = {
    'days': '待几天',
    'trip_date': '出发日期',
    'origin': '出发地',
    'lodging': '住宿',
}


class GreenAgent:
    """绿色低碳智能体核心引擎"""

    def __init__(
        self,
        knowledge_base_path: str = None,
        use_vector_db: bool = False,
        enable_rag: bool = True,
        use_llm: bool = True,
    ):
        IntentRecognizer, IntentType, IntentResult = _get_module("intent")
        ResponseGenerator, ResponseContext = _get_module("response")
        KnowledgeManager = _get_module("knowledge")
        ShortTermMemory, LongTermMemory = _get_module("memory")
        UserProfileManager, get_profile_updater, PersonalizedRecommendationEngine = _get_module(
            "profile"
        )

        self.intent_recognizer = IntentRecognizer()
        self.response_generator = ResponseGenerator(use_llm=use_llm)
        self.use_llm = use_llm

        if knowledge_base_path is None:
            from paths import KNOWLEDGE_BASE_DIR
            knowledge_base_path = str(KNOWLEDGE_BASE_DIR)
        self.knowledge_manager = KnowledgeManager(knowledge_base_path)

        self.rag_enabled = False
        self.rag_engine = None
        if enable_rag:
            self._init_rag_engine(knowledge_base_path)

        from memory.short_term import get_short_term_memory

        self.short_term_memory = get_short_term_memory()
        self.long_term_memory = LongTermMemory()
        self.profile_manager = UserProfileManager()
        self.dynamic_updater = get_profile_updater()
        self.recommendation_engine = PersonalizedRecommendationEngine()

        try:
            from utils.web_search import WebSearcher

            self.web_searcher = WebSearcher()
        except Exception as e:
            print(f"   - 网络搜索模块加载失败: {e}")
            self.web_searcher = None

        from agent.conversation_store import get_conversation_store

        self.conversation_store = get_conversation_store()
        self.active_conversations = self.conversation_store._conversations  # 兼容旧代码
        self.user_conversations = self.conversation_store._user_index  # 兼容旧代码
        self.use_vector_db = use_vector_db

        # LangGraph 支持
        self.use_langgraph = os.environ.get("USE_LANGGRAPH", "false").lower() == "true"
        self.langgraph_agent = None
        if self.use_langgraph:
            try:
                from agent.langgraph_agent import LangGraphAgent

                self.langgraph_agent = LangGraphAgent(
                    knowledge_base_path=knowledge_base_path,
                    use_vector_db=use_vector_db,
                    enable_rag=enable_rag,
                    use_llm=use_llm,
                )
                print("   - LangGraph 模式: 已启用 (实验特性)")
                print(
                    "     ⚠ 注意: LangGraph 分支尚未与 chat_enhanced 功能对等"
                    "(无 LLM 响应、无多轮上下文、缺早返)。生产建议保持 USE_LANGGRAPH=false。"
                )
            except Exception as e:
                print(f"   - LangGraph 模式: 启用失败 ({e})")
                self.use_langgraph = False

        print("绿色低碳智能体初始化完成")
        print(f"   - 知识库: {len(self.knowledge_manager.get_all_documents())} 篇文档")
        print(f"   - RAG 引擎: {'已启用' if self.rag_enabled else '未启用'}")
        print(f"   - LLM 支持: {'已启用' if use_llm else '未启用'}")
        print("   - 个性化推荐: 已启用")
        print(f"   - LangGraph: {'已启用' if self.use_langgraph else '未启用'}")

    def _init_rag_engine(self, knowledge_base_path: str):
        """初始化 RAG 引擎(统一使用 get_rag_engine 单例,不再自建实例)

        修复:聊天与调度/订阅者共用同一个引擎实例 + 同一 collection,
        否则政策更新重建的是单例,聊天用的实例永不重建。
        调参(collection=green_agent_knowledge、min_similarity=0.05、
        hybrid_search、semantic_weight=0.6、post_filter_threshold=0.005、
        initial_fetch_multiplier=4)统一在 rag_engine.get_rag_engine 工厂默认值里。
        """
        try:
            from rag.rag_engine import get_rag_engine

            self.rag_engine = get_rag_engine()
            if self.rag_engine.is_enabled:
                # 调度器/订阅者可能已初始化同一单例,直接复用,避免重复初始化
                self.rag_enabled = True
                print("[OK] RAG 引擎已就绪(单例)")
                return
            if self.rag_engine.initialize(knowledge_base_path):
                self.rag_enabled = True
                print("[OK] RAG 引擎初始化成功(单例)")
        except Exception as e:
            _logger.warning(f"RAG 引擎初始化失败: {e}")
            self.rag_enabled = False
            self.rag_engine = None

    # ========== Onboarding 用户引导 ==========

    def get_onboarding_status(self, user_id: str) -> Dict[str, Any]:
        """获取用户引导状态"""
        profile = self.profile_manager.get_profile(user_id, refresh=True)

        onboarding_completed = profile.get("onboarding_completed", False)
        current_step = profile.get("onboarding_step", 0)

        questions = self.profile_manager.get_onboarding_questions()

        return {
            "completed": onboarding_completed,
            "dismissed": bool(profile.get("onboarding_dismissed", False)),
            "current_step": current_step,
            "total_steps": len(questions),
            "questions": questions if not onboarding_completed else [],
            "progress_percentage": int((current_step / len(questions)) * 100) if questions else 100,
        }

    def skip_onboarding(self, user_id: str) -> Dict[str, Any]:
        """持久化账号的跳过选择,保留已有画像及完成状态。"""
        if not self.profile_manager.update_profile(user_id, {"onboarding_dismissed": True}):
            raise RuntimeError("Failed to save onboarding dismissal")
        return self.get_onboarding_status(user_id)

    def process_onboarding_answer(self, user_id: str, step: int, answer: Any) -> Dict[str, Any]:
        """处理引导问题的回答"""
        questions = self.profile_manager.get_onboarding_questions()

        current_question = None
        for q in questions:
            if q["step"] == step:
                current_question = q
                break

        if not current_question:
            return {"success": False, "error": "无效的步骤"}

        field = current_question["field"]
        profile = self.profile_manager.get_profile(user_id, refresh=True)

        if field == "primary_interests" and isinstance(answer, list):
            def add_interests(current):
                eco = current.setdefault('eco_profile', {})
                eco['primary_interests'] = list(dict.fromkeys((eco.get('primary_interests') or []) + answer))
            saved = self.profile_manager.mutate_profile(user_id, add_interests)
        elif field == "region":
            saved = self.profile_manager.update_basic_info(user_id, {"region": answer})
        elif field == "eco_knowledge":
            level_map = {"low": "beginner", "medium": "intermediate", "high": "advanced"}
            saved = self.profile_manager.update_eco_profile(
                user_id, {"knowledge_level": level_map.get(answer, "intermediate"),
                          "awareness_level": answer}
            )
        elif field == "behavior_stage":
            saved = self.profile_manager.update_eco_profile(user_id, {"behavior_stage": answer})
        else:
            saved = self.profile_manager.update_basic_info(user_id, {field: answer})

        if not saved:
            return {"success": False, "error": "答案未保存，请重试"}
        if not self.profile_manager.update_profile(user_id, {"onboarding_step": step}):
            return {"success": False, "error": "引导进度未保存，请重试"}

        next_step = step + 1
        next_question = None
        for q in questions:
            if q["step"] == next_step:
                next_question = q
                break

        # 已完成所有问题
        if next_question is None:
            # 各题已写入画像;直接完成,避免用 basic_info 重建并清空环保偏好。
            if not self.profile_manager.update_profile(
                user_id, {"onboarding_completed": True, "onboarding_dismissed": False}
            ):
                return {"success": False, "error": "完成状态未保存，请重试"}
            return {
                "success": True,
                "completed": True,
                "message": "太好了！你已经完成了初始设置。现在让我们开始吧！",
            }

        return {
            "success": True,
            "completed": False,
            "next_step": next_step,
            "next_question": next_question,
        }

    def start_onboarding(self, user_id: str) -> Dict[str, Any]:
        """开始引导流程"""
        if not self.profile_manager.update_profile(
            user_id, {"onboarding_step": 0, "onboarding_dismissed": False}
        ):
            raise RuntimeError("Failed to start onboarding")

        questions = self.profile_manager.get_onboarding_questions()

        return {
            "started": True,
            "total_steps": len(questions),
            "first_question": questions[0] if questions else None,
            "welcome_message": self._generate_onboarding_welcome(),
        }

    def _generate_onboarding_welcome(self) -> str:
        """生成欢迎消息"""
        return """欢迎来到绿色低碳智能体！

在开始之前，我想先了解一下你的情况，这样可以为你提供更个性化的建议。

这个过程大约需要1-2分钟，回答没有对错之分。

准备好了吗？让我们开始吧！"""

    # ========== 用户注册 ==========

    def register_user(self, user_info: Dict[str, Any] = None, account_id: str = None) -> str:
        """
        注册新用户

        Args:
            user_info: 用户信息字典（可选）
            account_id: 账号ID（可选，用于关联已有账号）

        Returns:
            user_id
        """
        user_id = str(uuid.uuid4())[:12]

        profile = {
            "user_id": user_id,
            "account_id": account_id,  # 关联的账号ID
            "registration_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "basic_info": {
                "age_group": user_info.get("age_group") if user_info else None,
                "gender": user_info.get("gender") if user_info else None,
                "region": user_info.get("region") if user_info else None,
                "income_level": user_info.get("income_level") if user_info else None,
                "family_type": user_info.get("family_type") if user_info else None,
            },
            "eco_profile": {
                "knowledge_level": self._estimate_knowledge_level(user_info)
                if user_info
                else "intermediate",
                "behavior_stage": "意向",
                "awareness_level": user_info.get("eco_awareness", "medium")
                if user_info
                else "medium",
                "primary_interests": user_info.get("interests", []) if user_info else [],
                "action_history": [],
                "completed_actions": [],
            },
            "communication_style": self._detect_communication_style(user_info)
            if user_info
            else "balanced",
            "preferences": {
                "content_depth": "balanced",
                "response_length": "medium",
                "tone": "encouraging",
            },
            "statistics": {
                "total_conversations": 0,
                "total_messages": 0,
                "questions_asked": 0,
                "actions_reported": 0,
                "feedback_given": 0,
                "suggestions_accepted": 0,
                "suggestions_rejected": 0,
            },
            "last_interaction": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        self.profile_manager.create_profile(user_id, profile)

        # 如果有关联账号，也关联到账号系统
        if account_id:
            try:
                from auth.account_manager import AccountManager

                account_mgr = AccountManager()
                account_mgr.link_user_profile(account_id, user_id)
            except Exception as e:
                print(f"[GreenAgent] 关联账号失败: {e}")

        if user_info and user_info.get("interests"):
            self.long_term_memory.update_preference(
                user_id, "topics", user_info["interests"], confidence=0.9
            )

        return user_id

    def _estimate_knowledge_level(self, user_info: Dict) -> str:
        """根据用户信息估算环保知识水平"""
        awareness = user_info.get("eco_awareness", "medium")
        level_map = {"low": "beginner", "medium": "intermediate", "high": "advanced"}
        return level_map.get(awareness, "intermediate")

    def _detect_communication_style(self, user_info: Dict) -> str:
        """检测沟通风格偏好"""
        age_str = user_info.get("age_group", "26-35")
        try:
            if isinstance(age_str, str) and "-" in age_str:
                age = int(age_str.split("-")[0])
            else:
                age = int(age_str)
        except (ValueError, TypeError):
            age = 30

        if age < 25:
            return "通俗"
        elif age < 45:
            return "平衡"
        else:
            return "专业"

    def apply_onboarding_to_profile(self, user_id: str, user_info: Dict = None) -> str:
        """已登录用户完成引导:把 user_info 合并进其账号关联画像,而非新建游离的独立 user_id。

        解决"引导创建的 user_id_U 与登录账号的 user_id_L 不一致 → 画像页空白"的问题。
        返回实际写入的 user_id(即账号关联 id)。
        """
        user_info = user_info or {}
        # 1) 基础信息
        self.profile_manager.update_basic_info(
            user_id,
            {
                "age_group": user_info.get("age_group"),
                "gender": user_info.get("gender"),
                "region": user_info.get("region"),
                "income_level": user_info.get("income_level"),
                "family_type": user_info.get("family_type"),
            },
        )
        # 2) 环保画像
        eco_updates = {}
        if user_info.get("eco_awareness") or user_info.get("eco_knowledge"):
            eco_updates["knowledge_level"] = self._estimate_knowledge_level(user_info)
            eco_updates["awareness_level"] = user_info.get("eco_awareness", "medium")
        interests = list(user_info.get("interests", []) or [])
        if interests:
            def add_interests(current):
                eco = current.setdefault('eco_profile', {})
                eco['primary_interests'] = list(dict.fromkeys((eco.get('primary_interests') or []) + interests))
            self.profile_manager.mutate_profile(user_id, add_interests)
        if eco_updates:
            self.profile_manager.update_eco_profile(user_id, eco_updates)
        # 3) 沟通风格 + 完成标记
        self.profile_manager.update_profile(
            user_id,
            {
                "communication_style": self._detect_communication_style(user_info),
                "onboarding_completed": True,
                "onboarding_dismissed": False,
                "onboarding_step": 8,
            },
        )
        # 4) 长期偏好
        if interests:
            try:
                self.long_term_memory.update_preference(
                    user_id, "topics", interests, confidence=0.9
                )
            except Exception:
                pass
        return user_id

    # ========== 个性化聊天 (RAG + 推荐) ==========

    @idempotent_agent_command
    @serialized_user_turn
    @scoped_agent_run
    def chat_enhanced(
        self, user_id: str, message: str, conversation_id: str = None, trace=None, user_city=None,
        user_location=None, start_new: bool = False, on_delta=None, cancel_event=None, plan_action=None,
        command_id=None, command_fingerprint=None,
    ) -> EnhancedAgentResponse:
        """统一会话入口:所有分支使用最近对话,并保存真实用户输入与最终回复。

        start_new=True(且 conversation_id 为空)时强制开新会话——「+ 新对话」用;
        否则复用该用户最近的活动会话(原行为不变)。

        on_delta(piece):真 token 流回调。给了就走流式(LLM 回答逐片回调,
        确定性模板分支整段回调一次),保证前端总能收到 `delta` 事件。
        cancel_event:threading.Event。置位后本轮尽快中止(抛 agent.trace.JobCancelled)。
        """
        from agent.trace import JobCancelled, Trace
        if trace is None:
            trace = Trace()
        # 用户一按「停止」,连会话读取都不必做
        if cancel_event is not None and cancel_event.is_set():
            raise JobCancelled()
        if isinstance(plan_action, dict) and plan_action.get('type') == 'travel_roads_continue':
            from agent.travel.road_continuation import CONTINUE_MESSAGE, RoadContinuationRejected, normalize_action
            normalize_action(plan_action)
            if not conversation_id or start_new or message != CONTINUE_MESSAGE or user_location:
                raise RoadContinuationRejected()
        # 记录是否真的走过流式;没有的话(缓存命中/模板分支/早返)整段补一次 delta,
        # 否则前端会出现"有 trace 没有正文"的空窗。
        streamed = {"any": False}

        def _delta(piece):
            streamed["any"] = True
            on_delta(piece)

        memory_step = trace.start("memory", "读取最近对话")
        # 只在真要开新会话时才传 start_new:老调用方(与测试替身)只接受两个位置参数,
        # 平白多传一个 kwarg 会把它们全打断。
        conversation_id = (
            self._manage_conversation(user_id, conversation_id, start_new=True)
            if start_new else self._manage_conversation(user_id, conversation_id)
        )
        bind_run_conversation(user_id, conversation_id)
        from agent.routing.demand import DialogueStateStore
        state_store = getattr(self, "_dialogue_store", None)
        if state_store is None:
            state_store = self._dialogue_store = DialogueStateStore()
        bind_run_journal(state_store, trace)
        memory = getattr(self, "short_term_memory", None)
        before = memory.get_conversation_history(conversation_id) if memory is not None else []
        if memory is not None and not before:
            from agent.understanding import DialogueStateStore
            store = getattr(self, "_dialogue_store", None)
            if store is None:
                store = self._dialogue_store = DialogueStateStore()
            legacy = store.load(user_id, conversation_id).get("recent", [])
            if legacy:
                entries = [{'role': entry['role'], 'content': str(entry.get('content', ''))}
                           for entry in legacy if entry.get('role') in ('user', 'assistant')]
                append = getattr(memory, 'add_messages', None)
                if callable(append):
                    if not append(conversation_id, entries, user_id=user_id):
                        trace.add('memory', '旧会话迁移未保存成功，保留原任务资料。', status='error')
                else:
                    for entry in entries:
                        memory.add_message(conversation_id, entry['role'], entry['content'])
                before = memory.get_conversation_history(conversation_id)
        history = self._recent_conversation_history(conversation_id)
        from agent.context_compactor import history_metrics
        trace.finish(memory_step, {"summary": f"已载入最近 {len(history)} 条对话消息，供本轮理解和回答使用。",
                                   **history_metrics(history, before)})
        try:
            from agent.conversation_commit import defer_conversation_writes
            with defer_conversation_writes(user_id, conversation_id):
                response = self._chat_enhanced_impl(
                    user_id, message, conversation_id, trace=trace, user_city=user_city,
                    user_location=user_location,
                    on_delta=_delta if on_delta is not None else None,
                    cancel_event=cancel_event,
                    plan_action=plan_action,
                )
            from agent.profile_commit import commit_receipt
            receipt = commit_receipt(trace)
            if receipt['status'] == 'failed':
                notice = '\n\n部分个人信息未保存成功，请稍后重试；本轮回答仍可查看。'
                response.message += notice
                if on_delta is not None and streamed["any"]:
                    on_delta(notice)
            # Freeze business metadata before the assistant/command receipt
            # transaction. Only delivery/run metadata may be added afterwards.
            info = dict(getattr(response, 'personalization_info', None) or {})
            info['profile_commit'] = receipt
            if receipt['updated_fields']:
                response.profile_updates = {**(getattr(response, 'profile_updates', None) or {}),
                                            'updated_fields': receipt['updated_fields']}
            state_store = getattr(self, '_dialogue_store', None)
            if state_store is not None:
                decision = state_store.load(user_id, conversation_id).get('last_decision')
                if decision:
                    info.setdefault('understanding', decision)
            response.personalization_info = info
            conversation_receipt = {"status": "unavailable", "saved": False}
            deferred_trace_steps = None
            if getattr(self, "short_term_memory", None) is not None:
                checkpoint_current_run(user_id, conversation_id)
                save_step = trace.start("memory", "保存本轮对话")
                from agent.travel.public_plan_reference import optional_reference
                public_reference = optional_reference((getattr(response, 'personalization_info', None) or {}).get('public_plan_ref'))
                context = current_run()
                if (public_reference is not None and (getattr(response, 'intent', None) != 'travel_planning' or context is None
                        or public_reference['run_id'] != context.run_id)):
                    public_reference = None
                response.personalization_info = dict(getattr(response, 'personalization_info', None) or {})
                response.personalization_info.pop('public_plan_ref', None)
                if public_reference is not None:
                    response.personalization_info['public_plan_ref'] = dict(public_reference)
                model_failed_before_save = (getattr(response, 'personalization_info', None) or {}).get('model', {}).get('success') is False
                expected_waiting = (context is not None and context.completion_status == 'waiting_user'
                                    and receipt['status'] != 'failed' and not model_failed_before_save)
                trace.finish(save_step, {"summary": "本轮提问和回复已保存，下轮会继续使用。"},
                             status="done", emit=False)
                final_step = trace.add("plan" if expected_waiting else "done",
                    "等待补充信息" if expected_waiting else "本轮未生成有效回答" if model_failed_before_save else "回答完成",
                    status="waiting_user" if expected_waiting else "error" if model_failed_before_save else "done",
                    emit=False)
                response.trace = trace.to_dict()
                deferred_trace_steps = (save_step, final_step, expected_waiting, model_failed_before_save)
                # LangGraph 自身已落库的轮次不重复写;其他早返统一在这里保存。
                current = self.short_term_memory.get_conversation_history(conversation_id)
                expected = [("user", message), ("assistant", response.message)]
                if current == before or [(m.get("role"), m.get("content")) for m in current[-2:]] != expected:
                    from agent.travel.presentation import presentation_snapshot
                    snapshot = presentation_snapshot(response)
                    from agent.commands import command_metadata, command_result_metadata
                    assistant_metadata = command_metadata()
                    command_result = command_result_metadata(response, context)
                    assistant_metadata.update(command_result)
                    if public_reference is not None:
                        assistant_metadata['public_plan_ref'] = dict(public_reference)
                    if snapshot is not None:
                        assistant_metadata['presentation'] = snapshot
                    if not assistant_metadata:
                        saved = self._save_conversation(conversation_id, user_id, message, response.message) is True
                    else:
                        saved = self._save_conversation(conversation_id, user_id, message, response.message,
                            assistant_metadata=assistant_metadata) is True
                else:
                    saved = (public_reference is None or optional_reference((current[-1].get('metadata') or {}).get('public_plan_ref')) == public_reference)
                conversation_receipt = {"status": "saved" if saved else "failed", "saved": saved}
                if saved:
                    trace.publish(save_step)
                else:
                    trace.finish(save_step, {"summary": "本轮对话保存失败，未宣称已保存；请稍后重试。"},
                                 status="error")
                    if expected_waiting:
                        trace.steps[final_step]['step'] = 'done'
                        trace.steps[final_step]['label'] = '回答完成'
                        trace.steps[final_step]['status'] = 'done'
                if not saved:
                    notice = '\n\n本轮对话未保存成功，重新打开后可能无法恢复；请稍后重试。'
                    response.message += notice
                    if on_delta is not None and streamed["any"]:
                        on_delta(notice)
                trace.publish(final_step)
            if on_delta is not None and not streamed["any"] and getattr(response, "message", ""):
                on_delta(response.message)
            info = dict(getattr(response, 'personalization_info', None) or {})
            info['conversation_commit'] = conversation_receipt
            response.personalization_info = info
            model_failed = (getattr(response, 'personalization_info', None) or {}).get('model', {}).get('success') is False
            waiting = (current_run() is not None and current_run().completion_status == 'waiting_user'
                       and conversation_receipt['saved'] is True and receipt['status'] != 'failed' and not model_failed)
            if deferred_trace_steps is None:
                trace.add("plan" if waiting else "done",
                          "等待补充信息" if waiting else "本轮未生成有效回答" if model_failed else "回答完成",
                          status="waiting_user" if waiting else "error" if model_failed else "done")
            response.trace = trace.to_dict()
            return response
        except Exception:
            for index, entry in enumerate(trace.steps):
                if entry.get("status") == "running":
                    trace.finish(index, status="error")
            trace.add("done", "本轮执行失败，请重试", status="error")
            raise

    def _chat_enhanced_impl(
        self, user_id: str, message: str, conversation_id: str = None, trace=None, user_city=None,
        user_location=None, on_delta=None, cancel_event=None, plan_action=None,
    ) -> EnhancedAgentResponse:
        """增强版聊天 - 使用 RAG 和个性化推荐

        user_city: 调用方解析的用户城市(实时定位/画像),供出行规划 geocode 消歧。
        user_location: 用户真实定位 dict(含 city/lat/lng/source),供出行规划精确消歧/起点。
        """
        # 由 user_location 推导城市(若未显式给 user_city)
        if user_location and not user_city:
            user_city = (user_location or {}).get("city", "") or ""
        from agent.trace import Trace

        if trace is None:
            trace = Trace()

        # 快捷指令:以 / 开头的命令直接路由到对应 skill/工具/处理器(对标 Claude Code / DSH 的 /command)
        if message.strip().startswith("/"):
            command, _, arguments = message.strip().partition(" ")
            if command == "/energy":
                message = "家庭节能规划 " + arguments
            else:
                return self._handle_command(user_id, message, conversation_id, trace=trace)

        from agent.understanding import DialogueStateStore, DemandInterpreter, advance_state
        from agent.intent import IntentType
        from utils.helpers import get_current_datetime
        import logging as _logging_p14
        import os as _os_p14
        _log_p14 = _logging_p14.getLogger(__name__)

        # A report may deliberately open a fresh chat. Its source must be
        # checked before any text can update this account's confirmed facts.
        from agent.energy.report_reply import resolve_report_reply
        report_reply = resolve_report_reply(user_id, message)
        if report_reply and not report_reply['valid']:
            trace.add('energy_planning', '方案反馈未关联', {'summary': report_reply['error']}, status='error')
            return EnhancedAgentResponse(message=report_reply['error'], conversation_id=conversation_id,
                intent='unknown', timestamp=get_current_datetime(), trace=trace.to_dict())
        if report_reply:
            message = '更新家庭节能方案。' + report_reply['answer']
            trace.add('energy_planning', '已关联当前账号方案反馈',
                      {'summary': '已核对方案归属，将按当前画像处理本次补充；保留新会话。',
                       'plan_id': report_reply['plan_id']})

        # P14 修复: 检查是否有真实可用的 LLM(非 mock)
        # 没有 API key 时不应假装使用 LLM,直接告诉用户"AI 推理暂不可用"
        # 修正 env 名(与 llm/client.py 实际读取的 key 名一致)+ 用 config 的占位符判定(含 sk-xxx)
        from config import _is_placeholder as _is_ph
        _llm_truly_available = False
        _api_key_envs = [
            "OPENAI_API_KEY", "ZHIPU_API_KEY", "BAIDU_API_KEY",
            "ALI_API_KEY", "MINIMAX_API_KEY", "DEEPSEEK_API_KEY",
        ]
        for _ek in _api_key_envs:
            _v = _os_p14.environ.get(_ek, "")
            if _v and not _is_ph(_v):
                _llm_truly_available = True
                break
        if not _llm_truly_available:
            try:
                from llm.user_keys import has_key
                _llm_truly_available = has_key(user_id)
            except Exception:
                pass

        conversation = self.active_conversations[conversation_id]
        store = getattr(self, "_dialogue_store", None)
        if store is None:
            store = self._dialogue_store = DialogueStateStore()
        state = store.load_for_update(user_id, conversation_id)
        selection_demand = None
        if plan_action is not None:
            from agent.travel.selection import selection_demand as resolve_selection
            try:
                if isinstance(plan_action, dict) and plan_action.get('type') == 'travel_roads_continue':
                    from agent.travel.road_continuation import normalize_action, resolve_continuation
                    from agent.routing.demand import Demand
                    action = normalize_action(plan_action)
                    source = resolve_continuation(store.path, user_id, conversation_id,
                        action['reference'], expected_revision=state.revision)
                    selection_demand = Demand(domain='travel', act='update', relation='continue',
                        intent='travel_planning', message=message, rule='itinerary_road_continuation',
                        itinerary_change={'op':'continue_public_roads', 'reference':source['reference'],
                                          'user_id':user_id, 'conversation_id':conversation_id})
                else:
                    selection_demand = resolve_selection(state, plan_action, user_id=user_id, conversation_id=conversation_id)
            except (ValueError, TypeError, KeyError):
                if isinstance(plan_action, dict) and plan_action.get('type') == 'travel_roads_continue':
                    reply = '补路未执行：请使用当前会话最新、地点均已核验且仍有效的公共行程引用。'
                    trace.add('review', '补路未执行', {'summary':reply}, status='error')
                    return EnhancedAgentResponse(message=reply, conversation_id=conversation_id, intent='unknown',
                        timestamp=get_current_datetime(), trace=trace.to_dict())
                trace.add('review','地点选择未应用',{'summary':'这张方案已更新或不属于当前会话，请使用本会话最新方案的候选按钮。'},status='error')
                return EnhancedAgentResponse(message='这张方案已更新或不属于当前会话，地点选择未应用。请使用本会话最新方案中的候选按钮。',
                    conversation_id=conversation_id,intent='unknown',timestamp=get_current_datetime(),trace=trace.to_dict())
        # 路由与回答使用同一份持久化消息;兼容升级前只存在 dialogue_state 的早返历史。
        persisted_history = self._recent_conversation_history(conversation_id)
        if persisted_history:
            state["recent"] = persisted_history
        from agent.travel.state import recover_legacy_task
        recover_legacy_task(state, user_id=user_id, conversation_id=conversation_id)
        manager = getattr(self, "profile_manager", None)
        from user_profile.conversation_facts import apply_explicit_profile_updates
        update_step = trace.start("profile", "保存本轮明确提供的个人信息")
        explicit_updates = {"updated_fields": [], "candidate_count": 0, "saved": True}
        from agent.energy.intake import contextual_energy_correction
        correction_patch = (contextual_energy_correction(message, state, user_id=user_id,
                            conversation_id=conversation_id)
                            if not report_reply and not state.get('energy_intake') else {})
        from agent.energy.delegation import get_delegation_level
        persist_profile_facts = self._trusted_tool_context(user_id)['delegation_level'] != 3
        trace._profile_preview = not persist_profile_facts
        if not persist_profile_facts:
            from user_profile.domain_mining import extract_household_patch
            preview = state.setdefault('household_preview', {})
            preview.update(extract_household_patch(message))
            preview.update(correction_patch)
        else:
            state.pop('household_preview', None)
        from agent.profile_commit import record_commit
        primary_recorded = False
        try:
            if manager and persist_profile_facts:
                from agent.energy.report_reply import apply_report_answer
                report_fields = apply_report_answer(manager, user_id, report_reply,
                    hints=self._parse_household_hints(report_reply['answer']) if report_reply else None)
                explicit_updates = apply_explicit_profile_updates(manager, user_id, message)
                explicit_updates['updated_fields'] = list(dict.fromkeys(
                    list(explicit_updates.get('updated_fields') or []) + report_fields))
                record_commit(trace, updated_fields=explicit_updates['updated_fields'],
                    saved=bool(explicit_updates.get('saved') or explicit_updates.get('status') == 'unchanged'),
                    revision=explicit_updates.get('revision'), candidate_count=explicit_updates.get('candidate_count', 0))
                primary_recorded = True
                correction_to_commit = {key: value for key, value in correction_patch.items()
                    if not any(field == key or field.endswith('.' + key)
                               for field in explicit_updates['updated_fields'])}
                if correction_to_commit:
                    from agent.energy.personalization import resolve_profile, remember_confirmed
                    from agent.energy.household_store import load_profile, save_profile
                    household, _ = resolve_profile(user_id, manager.get_profile(user_id, refresh=True),
                                                   load_profile(user_id))
                    household = self._merge_household_hints(household, correction_to_commit)
                    if not remember_confirmed(manager, user_id, household, correction_to_commit,
                                              source_text=message):
                        raise RuntimeError('Contextual household correction was not committed')
                    record_commit(trace, updated_fields=list(correction_to_commit), saved=True,
                                  candidate_count=len(correction_to_commit))
                    explicit_updates.update(saved=True, status='saved')
                    explicit_updates['updated_fields'] = list(dict.fromkeys(
                        explicit_updates['updated_fields'] + list(correction_to_commit)))
                    explicit_updates['candidate_count'] = max(explicit_updates.get('candidate_count', 0),
                                                               len(correction_to_commit))
                    try:
                        fresh = manager.get_profile(user_id, refresh=True)
                        explicit_updates['revision'] = fresh.get('updated_at')
                        record_commit(trace, saved=True, revision=explicit_updates['revision'])
                        from user_profile.domains import profile_memory_context
                        explicit_updates['memory_snapshot'] = profile_memory_context(fresh)
                    except Exception as exc:
                        _log.warning('Committed profile projection unavailable: %s', type(exc).__name__)
                        trace.add('memory', '个人信息已保存；派生快照暂不可用。', status='error')
                    try:
                        save_profile(user_id, household)
                    except Exception as exc:
                        _log.warning('Household snapshot refresh unavailable: %s', type(exc).__name__)
                try:
                    from user_profile.memory_bridge import sync_profile_memory
                    from memory.working import get_working_memory
                    sync_profile_memory(manager, user_id, explicit_updates,
                                        working_memory=get_working_memory(),
                                        long_term_memory=self.long_term_memory)
                except Exception as exc:
                    _log.warning('Profile memory projection unavailable: %s', type(exc).__name__)
                    trace.add('memory', '个人信息已保存；记忆投影暂不可用，继续使用主画像。', status='error')
            changed = explicit_updates.get("updated_fields") or []
            trace.finish(update_step, {"summary": "当前为只看不存模式，不将本轮补充写入个人画像。" if not persist_profile_facts else
                         f"已保存 {len(changed)} 项明确的个人信息；摘要与图谱使用同一份记录。" if changed
                         else "本轮没有需要保存的新个人信息。"},
                         status="done" if changed else "skipped")
        except Exception:
            _log.exception("Explicit profile update failed")
            explicit_updates["saved"] = False
            explicit_updates["status"] = 'failed'
            if primary_recorded:
                record_commit(trace, saved=False)
            trace.finish(update_step, {"summary": "部分个人信息未能保存，已经提交的字段仍保留。"}, status="error")
        if not primary_recorded:
            record_commit(trace, updated_fields=explicit_updates.get('updated_fields') or [],
                          saved=bool(explicit_updates.get('saved') or explicit_updates.get('status') == 'unchanged'),
                          revision=explicit_updates.get('revision'),
                          candidate_count=explicit_updates.get('candidate_count', 0))
        if correction_patch and persist_profile_facts and explicit_updates.get('status') == 'failed':
            return EnhancedAgentResponse(message='这次水价补充未能保存，请稍后重试；原有家庭信息已保留。',
                conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                trace=trace.to_dict())
        profile_step = trace.start("profile", "读取已保存的用户画像")
        main_profile = manager.get_profile(user_id, refresh=True) if manager else {}
        from user_profile.wiki_context import prepare_wiki_context
        wiki_step = trace.start("profile", "检索当前账号的分域Wiki")
        profile_wiki = prepare_wiki_context(user_id, message, main_profile)
        trace.finish(wiki_step, {"summary": f"召回 {len(profile_wiki.get('sources') or [])} 个相关Wiki页面；数值仍使用确认画像。"
                     if profile_wiki.get('enabled') else "Wiki未启用或暂不可用，继续读取结构化画像。",
                     "pages": len(profile_wiki.get('sources') or [])},
                     status="done" if profile_wiki.get('enabled') else "skipped")
        if manager and user_id != 'anonymous':
            try:
                from user_profile.domains import profile_memory_context
                from memory.working import get_working_memory
                get_working_memory().set(user_id, 'profile.confirmed', profile_memory_context(main_profile),
                                         agent_name='profile_read', importance=.5)
            except Exception as exc:
                _log.warning('Working profile projection unavailable: %s', type(exc).__name__)
                trace.add('memory', '工作记忆暂不可用，本轮直接使用已读取的主画像。', status='error')
        from agent.energy.personalization import profile_read_summary
        from agent.energy.household_store import load_profile
        stored_household = load_profile(user_id) if manager else None
        trace.finish(profile_step, profile_read_summary(user_id, main_profile, stored_household))
        # Pass only relevant non-identifying fields, not the entire profile/wiki.
        summary = {"family_type": (main_profile.get("basic_info") or {}).get("family_type"),
                   "priority": ((main_profile.get("behavior_profile") or {}).get("home_energy_usage") or {}).get("priority")}
        hints = self._parse_household_hints(message)

        # ====== P14: profile_mining 在意图分类前触发(任何含画像线索的消息都挖掘) ======
        # 这样用户分享"我家在北京,3 口人"时,即使被分类为 inform 也能被捕捉到
        global_profile_mining_meta: dict = {"skipped": True}
        mining_step = trace.start("profile", "检查本轮是否提供了新的画像信息")
        try:
            from agent.skills.profile_mining_skill import ProfileMiningSkill
            from agent.skills.skill import SkillContext
            mining_skill = ProfileMiningSkill()
            mining_result = mining_skill.execute(SkillContext(
                user_id=user_id, message=message,
                metadata={"candidate_only": True},
            ))
            if mining_result.success and mining_result.data:
                d = mining_result.data
                global_profile_mining_meta = {
                    "skipped": False,
                    "extracted_count": d.get("extracted_count", 0),
                    "written_to_graph": d.get("written_to_graph", 0),
                    "obsidian_paths": d.get("obsidian_paths", []),
                    "violations": d.get("violations", []),
                    "reasoning": d.get("reasoning", ""),
                }
                _log.info("[chat_enhanced] profile_mining extracted=%d, written=%d",
                          d.get("extracted_count", 0), d.get("written_to_graph", 0))
        except Exception as e:
            _log.warning("[chat_enhanced] profile_mining 集成失败(降级): %s", e)
        global_profile_mining_meta["confirmed_profile_updates"] = explicit_updates
        global_profile_mining_meta["written_to_graph"] = len(explicit_updates.get("updated_fields") or [])
        global_profile_mining_meta["extracted_count"] = max(global_profile_mining_meta.get("extracted_count", 0), explicit_updates.get("candidate_count", 0))
        if global_profile_mining_meta["written_to_graph"]:
            global_profile_mining_meta["skipped"] = False
        trace.finish(mining_step, {"summary": f"提取了 {global_profile_mining_meta.get('extracted_count', 0)} 项候选画像信息；只有明确自述经统一入口保存。"},
                     status="skipped" if global_profile_mining_meta.get("skipped", True) else "done")

        interpreter = DemandInterpreter(self.intent_recognizer, getattr(self, "_understanding_model", None), trace=trace)
        intent_step = trace.start("intent", "理解当前请求与上下文")
        if selection_demand is not None:
            demand = selection_demand
        elif report_reply:
            from agent.routing.demand import Demand
            demand = Demand(domain='energy', act='update', intent='energy_planning',
                            relation='new', message=message, evidence=report_reply['answer'][:300],
                            rule='owned_report_reply')
            state.pop('energy_intake', None)
            state.pop('intake_paused', None)
        elif correction_patch:
            from agent.routing.demand import Demand
            from agent.routing.task_context import task_message
            demand = Demand(domain='energy', act='update', intent='energy_planning', relation='resume',
                message=task_message(state, 'energy', message, user_id=user_id, conversation_id=conversation_id),
                rule='contextual_energy_correction', evidence='本轮提供了明确单位的家庭水价更正')
        else:
            from agent.travel.recovery import recovery_demand
            demand = recovery_demand(state, message, user_id=user_id, conversation_id=conversation_id)
            if demand is None:
                from agent.travel.itinerary import itinerary_turn
                demand = itinerary_turn(state, message, user_id=user_id, conversation_id=conversation_id)
            if demand is None:
                demand = interpreter.understand(message, state, summary, hints)
        intent_result = demand.intent_result()
        state = advance_state(state, demand, message)
        from agent.energy.task_state import record_priority
        record_priority(state, message)
        if demand.act == 'cancel' or demand.relation in ('switch', 'interrupt') or demand.domain == 'energy':
            state.pop('travel_retry', None)
        if demand.act == 'cancel':
            state.pop('household_preview', None)
        store.save(user_id, conversation_id, state)
        conversation.last_domain = intent_result.intent.value
        domain_label = {"energy": "家庭节能", "travel": "出行", "general": "当前话题"}.get(demand.domain, "当前话题")
        action_label = {"plan": "制定方案", "update": "补充并更新方案", "explain": "回答知识问题",
                        "clarify": "确认缺失信息", "cancel": "取消任务", "advise": "给出建议",
                        "greet": "回应问候", "report": "记录行动"}.get(demand.act, "回答问题")
        source_label = {'jev': 'Jev', 'model': '备用大模型', 'rules': '确定性规则'}.get(demand.source, demand.source)
        trace.finish(intent_step, {"summary": f"本轮将针对{domain_label}{action_label}。识别来源：{source_label}。",
                  "domain": demand.domain, "act": demand.act, "relation": demand.relation, "source": demand.source})
        message_analysis, profile_updates = {}, {}
        try:
            message_analysis = self.dynamic_updater.analyze_message(
                user_id, message, intent_result.intent.value, intent_result.entities
            )
    
            profile_updates = self._apply_dynamic_updates(user_id, message_analysis) if persist_profile_facts else {}
    
            # P6.C: 画像有更新时清缓存(避免新画像用旧 LLM 响应)
            if profile_updates:
                try:
                    from agent.cache import get_query_cache
    
                    cleared = get_query_cache().invalidate(user_id)
                    if cleared > 0:
                        import logging
    
                        logging.getLogger(__name__).info(
                            "[GreenAgent] QueryCache.invalidate user=%s cleared=%d (因画像更新)",
                            user_id,
                            cleared,
                        )
                except Exception as e:
                    import logging
    
                    logging.getLogger(__name__).warning(
                        "[GreenAgent] QueryCache.invalidate 异常(非致命): %s", e
                    )
    
        except Exception:
            _log.exception('Topic learning failed; confirmed profile remains authoritative')
        if demand.act == "cancel" or demand.act == "clarify":
            # A domain label must never override cancellation or a clarification.
            reply = "已取消当前任务。你可以开始新的话题。" if demand.act == "cancel" else demand.question or "请补充一下你希望我做什么。"
            if demand.act == "cancel":
                # 取消同时终止进行中的出行澄清问卷,免得下一轮又接着问。
                state.pop('travel_intake', None)
            if demand.act == 'clarify':
                from agent.run_context import mark_waiting_for_user
                mark_waiting_for_user(user_id, conversation_id)
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": reply}])[-6:]
            store.save(user_id, conversation_id, state)
            return EnhancedAgentResponse(message=reply,
                conversation_id=conversation_id, intent=intent_result.intent.value,
                timestamp=get_current_datetime(),
                personalization_info={"understanding": intent_result.context["understanding"],
                                     "profile_mining": global_profile_mining_meta},
                trace=trace.to_dict())
        if (intent_result.intent == IntentType.ENERGY_PLANNING
                or (demand.domain == "energy" and demand.act in ("plan", "update", "advise"))):
            effective_message = demand.message
            import re
            # 强制把 intent 设回 ENERGY_PLANNING(避免下游看到 UNKNOWN)
            if intent_result.intent != IntentType.ENERGY_PLANNING:
                try:
                    intent_result.intent = IntentType.ENERGY_PLANNING
                except Exception:
                    pass
            if state.get("expected_slot") == "family_size":
                import re
                if re.fullmatch(r"[一二三四五六七八九十两\d]+(?:个人|个|人|口)?[。\s]*", effective_message):
                    effective_message = re.sub(r"[个人口。\s]+$", "", effective_message) + "人"
            # P17:补数问卷进行中 → 逐项解析并回填;否则走正常规划
            if demand.rule == 'intake_opt_in':
                from agent.energy.intake import compute_intake_queue
                from agent.energy.personalization import resolve_profile
                from agent.energy.household_store import load_profile
                household, _ = resolve_profile(user_id, self.profile_manager.get_profile(user_id, refresh=True), load_profile(user_id))
                if not persist_profile_facts:
                    household = self._merge_household_hints(household, state.get('household_preview') or {})
                queue = compute_intake_queue(household)
                response = EnhancedAgentResponse(message=self._start_energy_intake(user_id, state, queue),
                    conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                    personalization_info={'energy_intake_active': bool(queue)})
                if queue:
                    from agent.run_context import mark_waiting_for_user
                    mark_waiting_for_user(user_id, conversation_id)
                if not queue:
                    state.pop('energy_intake', None)
                store.save(user_id, conversation_id, state)
                return response
            if state.get("energy_intake") and demand.relation == 'resume':
                intake = state['energy_intake']
                response = self._next_intake_response(user_id, conversation_id, state,
                    intake.get('queue') or [], intake.get('index', 0), intake.get('collected') or {},
                    intent_result, trace, _llm_truly_available, prefix='继续补充：')
                store.save(user_id, conversation_id, state)
                return response
            if (state.get("energy_intake") and not state.get('intake_paused')
                    and demand.act == 'update' and not report_reply):
                response = self._handle_energy_intake_answer(
                    user_id, effective_message, conversation_id, state, intent_result,
                    trace, llm_truly_available=_llm_truly_available,
                )
            else:
                # P14: 把全局 profile_mining_meta + llm 状态传给 _handle_energy_planning(供 HTML 报告用)
                from agent.energy.intake import intake_auto_enabled
                response = self._handle_energy_planning(
                    user_id, effective_message, conversation_id, intent_result,
                    profile_mining_meta=global_profile_mining_meta,
                    llm_truly_available=_llm_truly_available,
                    trace=trace,
                    auto_intake=intake_auto_enabled() and not bool(report_reply),
                    apply_message_hints=demand.relation != 'resume',
                    profile_overlay=state.get('household_preview') if not persist_profile_facts else None,
                )
                # Only prerequisites may block a plan. Precision fields are opt-in.
                _pi = getattr(response, "personalization_info", None) or {}
                if _pi.get("should_intake"):
                    intake_queue = _pi.get("intake_queue") or []
                    response.message += '\n\n' + self._start_energy_intake(user_id, state, intake_queue)
            from agent.energy.household_store import load_profile
            household = load_profile(user_id)
            state["expected_slot"] = "family_size" if not household or not household.family_size else "appliances" if not household.appliances else None
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": response.message[:1500]}])[-6:]
            if state.get("pending_tasks"):
                response.message += "\n你还有出行需求待处理，可以回复‘继续出行’。"
            store.save(user_id, conversation_id, state)
            response.trace = trace.to_dict()
            return response
        # 2026-10 内测:「根据我的画像推荐一个最适合我的低碳行动」这类"要一条日常小建议"
        # 的请求,不能被当成家庭节能方案(energy_plan),也不能被当通用建议闲聊带过。
        if demand.daily_action:
            daily_response = self._handle_daily_action(
                user_id, demand.message or message, conversation_id, trace=trace
            )
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": daily_response.message[:1500]}])[-6:]
            store.save(user_id, conversation_id, state)
            return daily_response
        message = demand.message
        # Explanations and concrete planning share the same routing in all engines.
        # ReAct 模式: LLM 自主选工具(USE_REACT=true 时),每步调用全程写进 trace,透明
        if demand.act in ("advise", "greet") and os.environ.get("USE_REACT", "false").lower() in ("1", "true", "yes", "on"):
            react_response = self.chat_react(
                user_id, message, conversation_id, trace=trace, user_city=user_city,
                user_location=user_location,
            )
            react_response.recommendations = self._profile_recommendation_cards(user_id)
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": react_response.message[:1500]}])[-6:]
            store.save(user_id, conversation_id, state)
            return react_response

        if demand.act in ("advise", "greet") and self.use_langgraph and self.langgraph_agent:
            graph_step = trace.start("llm", "运行 LangGraph 回答工作流")
            langgraph_response = self.langgraph_agent.chat(user_id, message, conversation_id)
            graph_metadata = getattr(langgraph_response, 'metadata', None)
            if (getattr(langgraph_response, 'intent', None) == 'error'
                    or not isinstance(graph_metadata, dict) or 'error' in graph_metadata):
                from agent.langgraph_agent import GraphExecutionError
                raise GraphExecutionError()
            trace.finish(graph_step, {"summary": "LangGraph 工作流已返回结果。"})
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": langgraph_response.message[:1500]}])[-6:]
            store.save(user_id, conversation_id, state)
            return EnhancedAgentResponse(
                message=langgraph_response.message,
                conversation_id=langgraph_response.conversation_id,
                intent=langgraph_response.intent,
                suggestions=langgraph_response.suggestions,
                knowledge_refs=langgraph_response.knowledge_refs,
                memory_hints=langgraph_response.memory_hints,
                profile_updates=langgraph_response.profile_updates,
                timestamp=langgraph_response.timestamp,
                personalization_info=langgraph_response.personalization_info,
                recommendations=langgraph_response.recommendations or self._profile_recommendation_cards(user_id),
                rag_context=graph_metadata.get("rag_context", ""),
                tool_result=getattr(langgraph_response, "tool_result", None),  # P6.S.23
                trace=trace.to_dict(),
            )

        IntentRecognizer, IntentType, IntentResult = _get_module("intent")
        ResponseGenerator, ResponseContext = _get_module("response")
        get_current_datetime = _get_module("helpers")[1]

        conversation.last_updated = get_current_datetime()
        user_profile = main_profile

        # P6.S.20: 记录意图分布 + 活跃 user
        try:
            from observability.metrics import get_metrics_collector

            get_metrics_collector().record_intent(intent_result.intent.value)
            if user_id and user_id != "anonymous":
                get_metrics_collector().record_user_activity(user_id)
        except Exception:
            pass

        # P6.S.10: 出行规划早返 — 直接走工具路径(对齐 chat() line 992-996 行为)
        # 不进 RAG,避免 LLM 拿到无关"出行"知识文档后瞎答
        if intent_result.intent == IntentType.TRAVEL_PLANNING:
            intake_response = self._handle_travel_intake(user_id, message, conversation_id, state,
                                                          intent_result, trace=trace)
            if intake_response is not None:
                state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": intake_response.message[:1500]}])[-6:]
                store.save(user_id, conversation_id, state)
                intake_response.trace = trace.to_dict()
                return intake_response
            travel_step = trace.start('travel_planning', '完成本轮出行规划')
            travel_resp = self._handle_travel_planning(
                user_id,
                message,
                conversation_id,
                intent_result,
                user_city=user_city,
                user_location=user_location,
                cancel_event=cancel_event,
                trace=trace,
                wiki_context=profile_wiki,
            )
            travel_output = getattr(travel_resp, 'tool_result', None)
            if getattr(travel_resp, '_itinerary_model', None) is not None:
                state['task_envelopes']['travel']['itinerary'] = travel_resp._itinerary_model
            from agent.travel.recovery import remember_route_failure
            remember_route_failure(state, message, travel_output, user_id=user_id, conversation_id=conversation_id)
            trace.finish(travel_step, {'summary': self._summarize_travel_output(travel_output) if isinstance(travel_output, dict) else '出行查询已结束，请查看返回结果。'})
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": travel_resp.message[:1500]}])[-6:]
            if state.get("pending_tasks"):
                travel_resp.message += "\n你还有家庭节能需求待处理，可以回复‘继续家庭节能’。"
            if getattr(travel_resp, '_public_plan_final', False) is True:
                public_reference = store.save(user_id, conversation_id, state, final_public_plan=True)
            else:
                store.save(user_id, conversation_id, state)
                public_reference = None
            travel_info = dict(travel_resp.personalization_info or {})
            travel_info.pop('public_plan_ref', None)
            if public_reference is not None:
                from agent.travel.public_plan_reference import normalize_reference
                travel_info['public_plan_ref'] = normalize_reference(public_reference)
            return EnhancedAgentResponse(
                message=travel_resp.message,
                conversation_id=travel_resp.conversation_id,
                intent="travel_planning",
                suggestions=travel_resp.suggestions or [],
                knowledge_refs=[],
                timestamp=travel_resp.timestamp,
                rag_context="",
                personalization_info=travel_info,
                recommendations=[],
                profile_updates={},
                tool_result=travel_resp.tool_result,  # P6.S.23: 透出 tool_result 给前端渲染地图
                trace=trace.to_dict(),
            )

        # P6.S.23: 位置查询早返 — 调 best_location() 直接答 city,不让 LLM 瞎说
        if intent_result.intent == IntentType.LOCATION_QUERY:
            location_response = self._handle_location_query(
                user_id, message, conversation_id, user_location=user_location
            )
            suffix = self._pending_intake_suffix(state)
            if suffix:
                location_response.message = (location_response.message or '') + suffix
            return location_response

        # 检查是否配置了任何 API Key
        api_providers = [
            ("API_KEY", ""),
            ("OPENAI_API_KEY", "openai"),
            ("MINIMAX_API_KEY", "minimax"),
            ("ZHIPU_API_KEY", "zhipu"),
            ("BAIDU_API_KEY", "baidu"),
            ("ALI_API_KEY", "ali"),
            ("DEEPSEEK_API_KEY", "deepseek"),
        ]
        has_api_config = any(
            os.getenv(key) and os.getenv(key) not in ("", "your_api_key_here")
            for key, _ in api_providers
        )

        if (
            not user_profile.get("onboarding_completed", False)
            and conversation.turn_count > 3
            and not has_api_config
        ):
            return EnhancedAgentResponse(
                message="我们还没完成初始设置，这样我无法为你提供最佳服务。让我们先完成设置吧！",
                conversation_id=conversation_id,
                intent="onboarding_reminder",
                timestamp=get_current_datetime(),
            )

        # P6.S.10: 意图门控 — 非知识/咨询类意图跳过 RAG
        NO_RAG_INTENTS = {
            IntentType.GREETING,
            IntentType.QUESTION,
            IntentType.UNKNOWN,
            IntentType.FEEDBACK,
            IntentType.ACTION_REPORT,
            IntentType.SUGGESTION_ACCEPT,
            IntentType.SUGGESTION_REJECT,
        }
        skip_rag = intent_result.intent in NO_RAG_INTENTS

        rag_context = ""
        knowledge_refs = []
        rag_results = []
        rag_step = None
        if not skip_rag and self.rag_enabled and self.rag_engine:
            rag_step = trace.start("rag", "检索与本轮问题相关的知识")
            try:
                rag_results = self.rag_engine.retrieve(message, top_k=5)
            except Exception as e:
                _logger.warning(f"[GreenAgent] RAG 检索失败(降级为空): {e}")
                rag_results = []
                trace.finish(rag_step, {"summary": "知识检索暂时不可用，本轮不引用检索结果。"}, status="error")
        if rag_results:
            context_parts = []
            for i, r in enumerate(rag_results, 1):
                grade = r.metadata.get("evidence_status", "unverified")
                evidence_rule = {
                    "verified_current": "可用于事实结论",
                    "verified_historical": "可用于对应历史年份，不代表当前年份",
                    "source_linked": "有来源但有效期未核验，具体数值需谨慎",
                    "unverified": "仅作背景线索，不可据此断言具体数值、政策或标准",
                }.get(grade, "仅作背景线索")
                context_parts.append(
                    f"[来源 {i} | 证据级别:{grade} | 使用限制:{evidence_rule}]: {r.get_summary()}"
                )
                ref_source = r.metadata.get("source_url") or r.metadata.get("source", "")
                knowledge_refs.append(
                    f"{ref_source} (证据:{grade}, 相似度:{r.score:.2f})"
                )
            rag_context = "\n\n".join(context_parts)

        if rag_step is not None:
            if trace.steps[rag_step]['status'] == 'running':
                trace.finish(rag_step, {"summary": f"检索到 {len(rag_results)} 条相关资料。", "hits": len(rag_results)})
        else:
            trace.add("rag", "跳过知识库检索", {"summary": "当前请求或服务配置不需要知识检索。"}, status="skipped")

        # 2026-10 内测:本地知识库的存档日期可能停留在 2024 年,而用户问的是"最近有什么新动态"。
        # 命中时效性信号、或本地召回为空/明显陈旧时,联网补一节「最新资讯(联网)」。
        live_section = self._live_search_section(message, rag_results, intent_result, trace)
        if live_section:
            rag_context = f"{rag_context}\n\n{live_section}" if rag_context else live_section

        self.profile_manager.record_interaction(
            user_id, self._map_intent_to_interaction(intent_result)
        )

        recall_step = trace.start("memory", "召回相关记忆")
        recent_memories = self._get_recent_memories(user_id)
        # P4-B.4: 真正的语义+时间召回,覆盖默认的"最近 3 条"
        try:
            recalled = self._recall_memories(message, user_id, limit=5)
            if recalled:
                # P6.S.18 fix: 之前只塞 60 字符标签,LLM 看不到内容
                # 改成 200 字符 + importance 标注(让 LLM 真正"记得"用户)
                recent_memories = [
                    f"[{m.get('type', 'memory')} | 重要度:{m.get('importance', 0.5):.2f}] {m.get('content', '')[:200]}"
                    for m in recalled
                ]
        except Exception as e:
            import logging

            logging.getLogger(__name__).warning("[GreenAgent] 记忆召回失败: %s", e)

        conversation_history = self._recent_conversation_history(conversation_id)
        trace.finish(recall_step, {"summary": f"召回 {len(recent_memories)} 条相关记忆。", "count": len(recent_memories)})

        personalization_ctx = self.profile_manager.get_personalization_context(user_id)
        strategy = dict(self.profile_manager.get_suggestion_strategy(user_id))
        if demand.act == "explain":
            strategy["focus"] = "解释本轮问题；不启动规划，不把假设或咨询记为用户事实。"

        # P4-D: 合并 strategy 字段到 personalization_ctx,供 LLM prompt 注入
        personalization_ctx = {
            **personalization_ctx,
            "focus": strategy.get("focus"),
            "suggestion_intensity": strategy.get("suggestion_intensity"),
            "action_complexity": strategy.get("action_complexity"),
            "tone": strategy.get("tone"),
            "example_focus": strategy.get("example_focus"),
            # P14: profile_mining 元数据(画像挖掘结果)
            "profile_mining": global_profile_mining_meta,
            "profile_wiki": {key: profile_wiki.get(key) for key in ('enabled', 'revision', 'sources', 'error')},
        }

        recommendation_step = trace.start("recommendations", "生成个性化推荐")
        recommendations = []
        # 放宽:知识查询 / 一般问题 / 建议 / 问候 都附上推荐,避免新用户拿 0 条推荐(P4-G e2e 修复)
        if intent_result.intent in [
            IntentType.ADVICE_REQUEST,
            IntentType.GREETING,
            IntentType.KNOWLEDGE_QUERY,
            IntentType.QUESTION,
        ] and demand.act != "explain":
            recs = self.recommendation_engine.generate_recommendations(user_profile, count=2)
            recommendations = [
                {
                    "action": r.action,
                    "category": r.category,
                    "reason": r.reason,
                    "carbon_saving": r.estimated_carbon_saving,
                    "examples": r.examples,
                }
                for r in recs
            ]
        trace.finish(recommendation_step, {"summary": f"生成 {len(recommendations)} 项推荐。", "count": len(recommendations)})

        # 将 RAG 检索结果转换为 ResponseContext 格式
        retrieved_knowledge = []
        if rag_results:
            for r in rag_results:
                retrieved_knowledge.append(
                    {
                        "title": r.metadata.get("title", ""),
                        "content": r.content,
                        "source": r.metadata.get("source", ""),
                        "source_url": r.metadata.get("source_url", ""),
                        "category": r.metadata.get("category", ""),
                        "evidence_status": r.metadata.get("evidence_status", "unverified"),
                    }
                )

        context = ResponseContext(
            user_profile=user_profile,
            conversation_history=conversation_history,
            retrieved_knowledge=retrieved_knowledge,
            recent_memories=recent_memories,
            intent_type=intent_result.suggested_response_type,
            wiki_context=profile_wiki,
            user_id=user_id,
            conversation_id=conversation_id,
        )
        from agent.routing.task_context import task_prompt_message
        context.task_context = task_prompt_message(state, demand.domain, user_id=user_id, conversation_id=conversation_id)
        context.conversation_id = conversation_id

        if demand.rule == 'knowledge_followup':
            context.application_instructions = (
                '本轮用户在承接最近一条知识回答的具体邀约。请按紧邻的用户问题和助手邀约展开，'
                '不要把更早暂停的路线或家庭方案当成本轮请求，不要重新追问旧路线起终点。'
                '涉及政策报名、补贴或最新规定时，若未提供当前官方证据，只说明核验途径；'
                '不要编造注册入口、金额、截止日期，也不要声称刚完成联网查证。')

        # P6.S.11: LLM_MOCK 状态变化时清缓存,避免 mock 响应被锁住
        try:
            import logging

            prev = getattr(self, "_last_llm_mock_state", None)
            cur = os.getenv("LLM_MOCK", "auto").strip().lower() in ("true", "1", "yes", "on")
            if prev is not None and prev != cur:
                from agent.cache import get_query_cache

                cleared = get_query_cache().invalidate(user_id)
                if cleared > 0:
                    logging.getLogger(__name__).info(
                        "[GreenAgent] LLM_MOCK 状态变更 (%s→%s),清 user=%s 缓存 cleared=%d",
                        prev,
                        cur,
                        user_id,
                        cleared,
                    )
            self._last_llm_mock_state = cur
        except Exception as e:
            import logging

            logging.getLogger(__name__).debug("[GreenAgent] LLM_MOCK 状态检测异常(非致命): %s", e)

        # P6.C: Query Cache — 命中时复用 message + suggestions,跳过 LLM 调用
        cached_response = None
        try:
            from agent.cache import get_query_cache

            # 相同问题在不同上下文中不能复用旧答案。
            from agent.cache.query_cache import build_cache_profile, model_cache_identity
            cache_message = message
            cache_profile = build_cache_profile(user_profile, history=conversation_history,
                task_state=state, model=model_cache_identity(user_id), conversation_id=conversation_id,
                wiki_fingerprint=profile_wiki.get('fingerprint', ''), rag_context=rag_context,
                working_memory=recent_memories)
            cached_response = get_query_cache().get(cache_message, user_id, cache_profile)
        except Exception as e:
            import logging

            logging.getLogger(__name__).warning("[GreenAgent] QueryCache.get 异常(非致命): %s", e)

        if cached_response:
            # 命中:复用 LLM 输出,其余字段(RAG/recs/profile/memory)仍跑
            response_data = {
                "message": cached_response["message"],
                "suggestions": cached_response.get("suggestions", []),
            }
        else:
            response_data = self._generate_personalized_response(
                message, context, intent_result, rag_context, personalization_ctx, strategy,
                trace=trace, on_delta=on_delta,
            )
            # 写缓存(失败不致命)
            try:
                from agent.cache import get_query_cache

                if response_data.get('cacheable', True) and not response_data.get('error'):
                    get_query_cache().set(
                        cache_message, user_id, cache_profile, response_data["message"],
                        response_data.get("suggestions", []),
                    )
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning(
                    "[GreenAgent] QueryCache.set 异常(非致命): %s", e
                )

        if demand.relation == 'interrupt':
            # 插话问别的事之后,把问卷没问完的那一项再问一遍。
            suffix = self._pending_intake_suffix(state)
            if suffix:
                response_data["message"] = (response_data.get("message") or '') + suffix

        state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": response_data["message"][:1500]}])[-6:]
        store.save(user_id, conversation_id, state)
        self.profile_manager.update_conversation_count(user_id)

        # P4-B.1: 接入记忆整合器(短→长)
        try:
            from memory.consolidation import get_consolidator

            consolidator = get_consolidator()
            consolidator.update_conversation_activity(conversation_id)
            consolidator.update_message_count(conversation_id, count=2)
            consolidated = consolidator.consolidate(user_id, conversation_id)
            if consolidated > 0:
                import logging

                logging.getLogger(__name__).info(
                    "[GreenAgent] 记忆整合: user=%s conv=%s saved=%d",
                    user_id,
                    conversation_id,
                    consolidated,
                )
        except Exception as e:
            import logging

            logging.getLogger(__name__).warning("[GreenAgent] 记忆整合失败(非致命): %s", e)

        trace.add(
            "done", "生成回答",
            {"cached": bool(cached_response), "chars": len(response_data["message"])},
        )

        return EnhancedAgentResponse(
            message=response_data["message"],
            conversation_id=conversation_id,
            intent=intent_result.intent.value,
            suggestions=response_data.get("suggestions", []),
            knowledge_refs=knowledge_refs,
            memory_hints=recent_memories,
            profile_updates=profile_updates,
            timestamp=get_current_datetime(),
            rag_context=rag_context,
            personalization_info=personalization_ctx,
            recommendations=recommendations,
            trace=trace.to_dict(),
        )

    def _handle_command(
        self, user_id: str, message: str, conversation_id: str, trace=None
    ) -> "EnhancedAgentResponse":
        """快捷指令解析 — 对标 Claude Code / DSH 的 /command。

        支持:
          /help          列出命令
          /energy        家庭节能规划(复用 _handle_energy_planning)
          /profile       查看当前用户画像摘要
          /skills        列出已注册技能
          /tools         列出已注册工具
          /tool <name> [ JSON]  直接调用某个工具(走 ToolRegistry / dispatch)
          /skill <name>  直接调用某个技能(走 SkillExecutor)
        调用全程记录进 trace,前端"🔍 思考过程"可见。
        """
        from utils.helpers import get_current_datetime
        from agent.trace import Trace

        if trace is None:
            trace = Trace()
        parts = (message or "").strip().split()
        cmd = (parts[0].lstrip("/") or "help").lower() if parts else "help"
        args = parts[1:]
        trace.add("command", "识别快捷指令", {"cmd": "/" + cmd, "args": args}, status="done")

        def _resp(msg, suggestions=None, trace_extra=None):
            return EnhancedAgentResponse(
                message=msg,
                conversation_id=conversation_id,
                intent="command",
                suggestions=suggestions or [],
                timestamp=get_current_datetime(),
                trace=trace.to_dict(),
            )

        # /help
        if cmd == "help":
            trace.add("command", "返回命令帮助", status="done")
            return _resp(
                self._command_help(),
                ["/energy", "/skills", "/tools", "/tool daily_eco_tip", "/profile"],
            )

        # /energy → 家庭节能规划
        if cmd == "energy":
            trace.add("command", "调用节能规划(skill=energy_planning)", status="running")
            return self._handle_energy_planning(
                user_id, (" ".join(args) if args else "家庭节能规划"), conversation_id, None
            )

        # /profile → 画像摘要
        if cmd == "profile":
            try:
                from user_profile.summary import build_profile_summary
                profile = self.profile_manager.get_profile(user_id, refresh=True)
                basic = profile.get("basic_info", {})
                eco = profile.get("eco_profile", {})
                fields = build_profile_summary(profile)["fields"]
                lines = [
                    "👤 你的画像摘要：",
                    f"- 地区: {fields['region']['display']}",
                    f"- 年龄段: {fields['age_group']['display']}",
                    f"- 收入: {basic.get('income_level') or '未填'}",
                    f"- 家庭: {fields['family']['display']}",
                    f"- 行为阶段: {eco.get('behavior_stage') or '意向'}",
                    f"- 关注领域: {', '.join(eco.get('primary_interests') or []) or '未填'}",
                    f"- 已完成引导: {'是' if profile.get('onboarding_completed') else '否'}",
                ]
                trace.add("command", "读取用户画像", status="done")
                return _resp("\n".join(lines), ["/energy", "帮我做家庭节能规划"])
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning("[command] profile 失败: %s", e)
                return _resp(f"读取画像失败: {e}", ["/help"])

        # /skills → 列出已注册技能(含中文名 + 用途 + 类别)
        if cmd == "skills":
            try:
                from agent.skills import get_skill_executor

                exec_ = get_skill_executor()
                names = exec_.list_all()
                lines = ["🎯 已注册技能:"]
                for n in names:
                    sk = exec_.get(n)
                    name_cn = getattr(sk, "name_cn", "") or ""
                    desc = getattr(sk, "description", "") or ""
                    cat = getattr(sk, "category", "") or ""
                    lines.append(
                        f"· {n}{'（' + name_cn + '）' if name_cn else ''} — {desc}"
                        + (f"  [{cat}]" if cat else "")
                    )
                lines.append("\n（/skill <name> 查看详情并调用）")
                trace.add("command", "列出已注册技能", {"count": len(names)}, status="done")
                return _resp("\n".join(lines), ["/skill energy_planning", "/skills"])
            except Exception as e:
                return _resp(f"列技能失败: {e}", ["/help"])

        # /tools → 列出已注册工具
        if cmd == "tools":
            try:
                from agent.tools import get_registry

                names = get_registry().list_all()
                trace.add("command", "列出已注册工具", {"count": len(names)}, status="done")
                return _resp(
                    "🔧 已注册工具:\n" + "\n".join(f"· {n}" for n in names)
                    + "\n\n（可用 /tool <name> 调用）",
                    ["/tool daily_eco_tip"],
                )
            except Exception as e:
                return _resp(f"列工具失败: {e}", ["/help"])

        # /tool <name> → 直接调用某个工具
        if cmd == "tool":
            name = args[0] if args else ""
            tool_args = " ".join(args[1:]) if len(args) > 1 else "{}"
            if not name:
                return _resp("用法: /tool <工具名> [JSON参数]", ["/tools", "/help"])
            try:
                from agent.tool_dispatcher import dispatch_tool_call

                trace.add("command", "调用工具", {"tool": name}, status="running")
                trusted = self._tool_context_for_turn(user_id, conversation_id)
                if name == 'travel_planning':
                    import json
                    explicit = json.loads(tool_args)
                    if isinstance(explicit, dict) and all(isinstance(explicit.get(k), str) and explicit[k].strip()
                                                          for k in ('origin', 'destination')):
                        # Explicit user commands can start a different route.
                        trusted.pop('travel_task', None)
                result = dispatch_tool_call(name, tool_args, ctx=trusted)
                out = result.get("output") if result.get("success") else str(result.get("error"))
                trace.add("command", "工具执行结果", {"success": result.get("success")}, status="done")
                return _resp(f"🔧 /tool {name} 结果:\n\n{out}", ["/tools", "/energy"])
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning("[command] tool 调用失败: %s", e)
                return _resp(f"工具调用失败: {e}", ["/help"])

        # /skill <name> → 直接调用某个技能
        if cmd == "skill":
            name = args[0] if args else ""
            if not name:
                return _resp("用法: /skill <技能名>", ["/skills", "/help"])
            try:
                from agent.skills import get_skill_executor

                exec_ = get_skill_executor()
                skill = exec_.get(name)
                if not skill:
                    return _resp(f"未找到技能: {name}。可用: {', '.join(exec_.list_all())}", ["/skills"])
                trusted = self._tool_context_for_turn(user_id, conversation_id)
                if trusted['delegation_level'] == 3 and name in ('profile_update', 'profile_intake', 'profile_mining'):
                    return _resp('当前为只看不存模式，未执行画像写入。', ['/profile', '/skills'])
                trace.add("command", "调用技能", {"skill": name}, status="running")
                from agent.skills.skill import SkillContext

                ctx = SkillContext(
                    user_id=user_id,
                    conversation_id=conversation_id,
                    message=' '.join(args[1:]),
                    metadata={
                        **trusted,
                        "operation": "plan",
                        "delegation_level": trusted['delegation_level'],
                        "history": self._recent_conversation_history(conversation_id),
                        "profile_manager": self.profile_manager,
                    },
                )
                result = skill.execute(ctx)
                data = result.data
                if isinstance(data, dict) and data.get("summary"):
                    out = data["summary"]
                else:
                    out = data
                trace.add("command", "技能执行结果", {"success": result.success}, status="done")
                return _resp(f"🎯 /skill {name} 结果:\n\n{out}", ["/energy", "/skills"])
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning("[command] skill 调用失败: %s", e)
                return _resp(f"技能调用失败: {e}", ["/help"])

        # 未知命令
        return _resp(f"未知命令 /{cmd}。输入 /help 查看可用命令。", ["/help"])

    def _command_help(self) -> str:
        return (
            "📋 可用快捷指令:\n"
            "/help                    查看命令列表\n"
            "/energy                  家庭节能规划(节水/节电/节气)\n"
            "/profile                 查看我的画像摘要\n"
            "/skills                  列出已注册技能\n"
            "/tools                   列出已注册工具\n"
            "/tool <名字> [JSON]      直接调用某个工具\n"
            "/skill <名字>            直接调用某个技能\n\n"
            "也可以直接用自然语言聊天。"
        )

    @scoped_agent_run
    def chat_react(
        self, user_id: str, message: str, conversation_id: str = None, trace=None, user_city=None,
        user_location=None,
    ) -> "EnhancedAgentResponse":
        """ReAct 主聊天:LLM 根据工具列表自主选择调用哪个工具,每步透明(写进 trace)。

        仅当 USE_REACT=true 时由 chat_enhanced 调用;否则仍走确定性管线。
        trace 由 SSE 实时流传入(携带 on_step),使每步都实时推给前端。
        user_city/user_location: 用户真实城市/定位(实时坐标),经 ctx 注入工具(如 travel_planning)。
        """
        from agent.trace import Trace
        from utils.helpers import get_current_datetime
        from llm import get_llm_client
        from agent.tool_dispatcher import run_react_loop
        from observability.trace import new_trace_id

        if trace is None:
            trace = Trace()
        trace.add("react", "进入 ReAct(LLM 自主选工具)模式", status="done")

        # 解析用户城市:优先调用方传入 user_city,其次 user_location.city,再画像/默认
        city = (user_city or "").strip()
        if not city and user_location:
            city = (user_location.get("city") or "").strip()
        if not city:
            try:
                from utils.geolocate import best_location
                geo = best_location(handler=None, user_id=user_id)
                if geo and geo.city:
                    city = geo.city
            except Exception:
                city = ""
        tool_ctx = self._tool_context_for_turn(user_id, conversation_id, city=city, location=user_location)

        profile = self.profile_manager.get_profile(user_id)

        # 知识库上下文(尽力而为)
        rag_context = ""
        rag_step = None
        rags = []
        try:
            if self.rag_enabled and self.rag_engine:
                rag_step = trace.start("rag", "检索与本轮问题相关的知识")
                rags = self.rag_engine.retrieve(message, top_k=5)
                if rags:
                    rag_context = "\n\n".join(
                        f"[来源 {i}]: {r.get_summary()}" for i, r in enumerate(rags, 1)
                    )
                    trace.finish(rag_step, {"summary": f"检索到 {len(rags)} 条相关资料。", "hits": len(rags)})
                else:
                    trace.finish(rag_step, {"summary": "未检索到相关资料，本轮不引用检索结果。", "hits": 0})
            else:
                trace.add("rag", "跳过知识库检索", status="skipped")
        except Exception as e:
            import logging

            logging.getLogger(__name__).warning("[react] RAG 检索失败: %s", e)
            if rag_step is not None:
                trace.finish(rag_step, {"summary": "知识检索暂时不可用，本轮不引用检索结果。"}, status="error")

        # 2026-10 内测:ReAct 路径同样补「最新资讯」,避免两条链路行为不一致。
        react_intent = self.intent_recognizer.recognize(message)
        live_section = self._live_search_section(message, rags, react_intent, trace)
        if live_section:
            rag_context = f"{rag_context}\n\n{live_section}" if rag_context else live_section

        react_instruction = self._react_system_prompt()
        messages = [
            {"role": "system", "content": react_instruction},
        ]
        # 用户画像上下文(让 LLM 知道"这是谁")
        try:
            from user_profile.summary import build_profile_summary
            fields = build_profile_summary(profile)["fields"]
            eco = profile.get("eco_profile", {})
            prof_lines = [
                f"用户地区: {fields['region']['display']}",
                f"年龄段: {fields['age_group']['display']}",
                f"家庭: {fields['family']['display']}",
                f"行为阶段: {eco.get('behavior_stage') or '意向'}",
                f"关注领域: {', '.join(eco.get('primary_interests') or []) or '无'}",
            ]
            messages.append({"role": "system", "content": "[用户画像]\n" + "\n".join(prof_lines)})
        except Exception:
            pass
        # 身份上下文:让 LLM 知道当前 user_id,调用需要 user_id 的工具时直接填入,不要向用户索要
        messages.append(
            {
                "role": "system",
                "content": (
                    f"[身份上下文] 当前用户 user_id = {user_id}。"
                    "凡工具参数要求 user_id 的,直接填这个值,不要向用户询问。"
                ),
            }
        )
        # 位置上下文:让 LLM 知道用户当前定位(浏览器/IP/画像解析),回答"我当前位置/出发地"或出行时直接用
        try:
            loc = user_location or {}
            loc_parts = []
            if loc.get("detail"):
                loc_parts.append(f"具体位置={loc.get('detail')}")
            if loc.get("city"):
                loc_parts.append(f"城市={loc.get('city')}")
            if loc.get("lat") and loc.get("lng"):
                loc_parts.append(f"坐标=({float(loc['lng']):.4f},{float(loc['lat']):.4f})")
            if loc.get("source"):
                loc_parts.append(f"来源={loc.get('source')}")
            if loc_parts:
                messages.append({
                    "role": "system",
                    "content": ("[位置上下文] 当前用户定位: " + "、".join(loc_parts)
                                + "。只有最近10分钟内的浏览器定位或用户选点才可作为当前出发点。"
                                  "画像地区和IP推测只代表城市线索；默认北京不代表用户位置。"
                                  "地址缺失时使用坐标并说明精度，不编造街道或家庭地址。"),
                })
        except Exception:
            pass
        from user_profile.wiki_context import prepare_wiki_context, wiki_prompt_message
        react_wiki = prepare_wiki_context(user_id, message, profile)
        wiki_message = wiki_prompt_message(react_wiki)
        if wiki_message:
            trace.add('profile', '已召回相关分域Wiki', {'pages': len(react_wiki.get('sources') or [])})
        knowledge = []
        for item in rags:
            metadata = getattr(item, 'metadata', None) or {}
            knowledge.append({**{key: metadata.get(key, '') for key in ('title', 'source', 'source_url')},
                              'evidence_status': metadata.get('evidence_status') or 'unverified',
                              'content': item.get_summary()})
        if live_section:
            knowledge.append({'content': live_section, 'source': '本轮联网搜索',
                              'evidence_status': 'unverified'})
        pack = self._context_pack_for_turn(user_id, conversation_id, message, profile,
                                           wiki=wiki_message, knowledge=knowledge)
        messages.extend(pack.messages())
        history = self._recent_conversation_history(conversation_id)
        messages.extend(history)
        messages.append({"role": "user", "content": message})

        llm = get_llm_client()
        from agent.tools import get_registry

        tool_names = get_registry().list_all()
        mcp_tool_count = sum(1 for n in tool_names if str(n).startswith("mcp_"))
        trace.add("llm", "准备模型输入", {"summary": f"模型将结合当前任务、画像、相关记忆和最近 {len(history)} 条对话回答；可按需调用工具。",
                                          "context_pack": pack.summary()})

        result = run_react_loop(
            messages,
            llm,
            tool_names=tool_names,
            max_steps=4,
            trace_id=new_trace_id(),
            ctx=tool_ctx,
            reflect=True,
            trace=trace,
            budget=current_run().budget if current_run() is not None else None,
        )

        # 回填 travel_planning 工具输出为 tool_result(前端出行地图需要 origin/dest/routes/坐标)
        travel_tool_result = None

        # 工具执行过程已由循环实时发出;此处仅回填结构化地图结果。
        for tc in result.get("tool_calls", []):
            out = tc.get("output")
            # 取最后一次成功的 travel_planning 结构化数据作为 tool_result,供前端渲染地图
            if tc.get("name") == "travel_planning" and tc.get("success") and isinstance(out, dict):
                travel_tool_result = out
        trace.add(
            "react", "ReAct 循环结束",
            {
                "steps": result.get("steps", 0),
                "tool_calls": len(result.get("tool_calls", [])),
                "success": result.get("success"),
            },
            status="done" if result.get("success") else "error",
        )

        return EnhancedAgentResponse(
            message=result.get("content", "（ReAct 返回为空）"),
            conversation_id=conversation_id,
            intent="react",
            suggestions=[],
            timestamp=get_current_datetime(),
            tool_result=travel_tool_result,
            personalization_info={'model': {'success': bool(result.get('success')),
                'error_code': result.get('error_code')}},
            trace=trace.to_dict(),
        )

    @staticmethod
    def _summarize_travel_output(out: dict) -> str:
        """把 travel_planning 工具输出浓缩成 trace 可读串:数据来源 + 各线路摘要。"""
        src = out.get("source", "高德地图API")
        routes = out.get("routes", []) or []
        lines = []
        for r in routes[:4]:
            t = r.get("type", "?")
            ln = r.get("line", "")
            km = r.get("distance_km", "?")
            lines.append(f"{t}:{ln}({km}km)")
        if lines:
            return f"来源[{src}] " + " | ".join(lines)
        return f"来源[{src}]"

    def _react_system_prompt(self) -> str:
        """ReAct 的 system prompt —— 委托统一人格+护栏底座(system_prompt.py),
        再拼接动态工具列表,提高 LLM 调对工具的概率。"""
        from agent.system_prompt import build_react_system_prompt

        tool_lines = []
        try:
            from agent.tools import get_registry

            reg = get_registry()
            for name in reg.list_all():
                inst = reg.get(name)
                desc = getattr(inst, "description", "") or ""
                params = getattr(inst, "parameters", None) or []
                if params:
                    param_str = ", ".join(
                        f"{p.get('name')}({p.get('type')}{'·必填' if p.get('required') else ''})"
                        for p in params
                    )
                else:
                    param_str = "无参数"
                tool_lines.append(f"- **{name}**: {desc}  参数: {param_str}")
        except Exception:
            tool_lines.append("(工具列表读取失败,按描述选择)")

        return build_react_system_prompt(tool_lines)

    def _map_intent_to_interaction(self, intent_result) -> str:
        """映射意图到交互类型"""
        IntentType = _get_module("intent")[1]
        mapping = {
            IntentType.KNOWLEDGE_QUERY: "question",
            IntentType.ADVICE_REQUEST: "question",
            IntentType.ACTION_REPORT: "action",
            IntentType.FEEDBACK: "feedback",
            IntentType.SUGGESTION_ACCEPT: "accept",
            IntentType.SUGGESTION_REJECT: "reject",
        }
        return mapping.get(intent_result.intent, "question")

    def _handle_location_query(
        self, user_id: str, message: str, conversation_id: str, user_location=None
    ) -> "EnhancedAgentResponse":
        """P6.S.23: 位置查询早返 — 调 best_location() 直接答 city,不让 LLM 瞎说

        三层 fallback: 浏览器定位 → IP 反查 → 画像默认 → 失败兜底
        """
        from utils.geolocate import best_location, normalize_browser_location

        get_current_datetime = _get_module("helpers")[1]

        try:
            geo = (normalize_browser_location(user_location) if user_location and
                   user_location.get('source') == 'browser' else best_location(handler=self, user_id=user_id))
        except Exception as e:
            import logging

            logging.getLogger(__name__).warning("[LocationQuery] best_location 失败: %s", e)
            geo = None

        if geo is None:
            msg = (
                "📍 我目前**没有拿到你的位置信息**。\n\n"
                "可以试试以下方式:\n"
                "1. 在浏览器顶部的位置权限弹窗里点「允许」,我就能拿到精确位置\n"
                "2. 在聊天里直接告诉我你的城市(如「我在上海」),我会记住\n"
                "3. 完成 onboarding 时填写所在城市,作为默认 fallback"
            )
            location_dict = {"source": "none", "city": "", "region": "", "country": "中国"}
        else:
            city = geo.city or "未知城市"
            region = geo.region or ""
            source = geo.source
            source_label = {
                "browser": "浏览器授权定位",
                "ip": "IP 反查",
                "profile": "画像默认",
                "none": "无定位数据",
            }.get(source, source)
            region_suffix = f"({region})" if region and region != city else ""
            if source == 'browser':
                accuracy = f"约 ±{round(geo.accuracy_m)} 米" if geo.accuracy_m is not None else "设备未提供精度"
                place = geo.detail or city
                msg = f"📍 浏览器定位显示：**{place}**{region_suffix}\n\n精度：{accuracy}。"
                if geo.error_code:
                    msg += "\n地址解析或坐标转换暂不可用，可直接填写具体出发地点。"
            else:
                msg = "📍 还没有获得你的实时位置，请点击页面的「使用当前位置」并允许位置权限，或填写具体出发地点。"
                if source == 'profile':
                    msg += f"\n画像保存的常住地区为 **{city}**，它不能确定你此刻的位置。"
                elif source != 'default':
                    msg += f"\n网络只能推测城市为 **{city}**，不能确定街道或出发点。"
            location_dict = geo.to_dict() if hasattr(geo, "to_dict") else {"city": city, "region": region, "source": source}

        # P6.S.23: 即便没拿到 location,也要把意图正确写回对话,避免循环
        try:
            self._save_conversation(conversation_id, user_id, message, msg)
        except Exception:
            pass

        return EnhancedAgentResponse(
            message=msg,
            conversation_id=conversation_id,
            intent="location_query",
            suggestions=[
                f"{location_dict.get('city') or '你所在城市'} 的低碳出行建议",
                "附近的新能源补贴",
                "本地的最新环保政策",
            ],
            knowledge_refs=[],
            memory_hints=[],
            profile_updates={},
            timestamp=get_current_datetime(),
            rag_context="",
            personalization_info={"location": location_dict},
            recommendations=[],
            tool_result={"location": location_dict},
        )

    def _handle_energy_planning(
        self, user_id: str, message: str, conversation_id: str, intent_result,
        profile_mining_meta: Optional[dict] = None, llm_truly_available: bool = False,
        trace=None, auto_intake: bool = False, apply_message_hints: bool = True,
        profile_overlay: Optional[dict] = None, cancel_event=None,
    ) -> "EnhancedAgentResponse":
        """Compatibility entry; household stages have one authoritative handler."""
        from agent.domain_execution import DomainInvocation, run_domain
        from agent.energy.handler import EnergyHandler, EnergyOptions, EnergyServices
        from agent.run_context import current_run
        from agent.trace import Trace
        context = current_run()
        services = EnergyServices(
            profile_manager=self.profile_manager, state_store=getattr(self, '_dialogue_store', None),
            merge_hints=self._merge_household_hints, trusted_context=self._trusted_tool_context,
            load_history=self._recent_conversation_history, context_pack=self._context_pack_for_turn,
            response_factory=EnhancedAgentResponse, logger=_log,
        )
        options = EnergyOptions(profile_mining_meta, llm_truly_available, auto_intake,
                                apply_message_hints, profile_overlay)
        invocation = DomainInvocation(user_id, conversation_id, message, trace=trace or Trace(),
            cancel_event=cancel_event if cancel_event is not None else context.cancel_event if context else None)
        return run_domain(EnergyHandler(services, options), invocation)

    def _start_energy_intake(self, user_id: str, state: dict, queue: list) -> str:
        """Ask only the selected scope; original task lives in the session envelope."""
        queue = list(dict.fromkeys(queue))
        state["energy_intake"] = {"queue": queue, "index": 0, "collected": {},
                                  "scope": "required" if set(queue) <= {"family_size", "appliances"} else "optional"}
        if not queue:
            from agent.routing.dialogue_act import clear as clear_dialogue_act
            clear_dialogue_act(state)
            return "目前没有需要补充的字段，可以直接按现有信息使用方案。"
        from agent.routing.dialogue_act import set_slot_filling
        from utils.helpers import get_current_datetime
        set_slot_filling(state, 'energy', queue[0], attempts=0,
                         asked_at=get_current_datetime(), queue=queue)
        from agent.energy.intake import ask_question
        return ("可以一次告诉我多个已知信息，也可以逐项补充。\n\n" + ask_question(queue[0])
                + "\n\n（回复「不知道」跳过这项；「够了」停止补充。）")

    def _energy_task_message(self, state, user_id, conversation_id):
        from agent.routing.task_context import task_message
        return task_message(state, 'energy', fallback='请按已保存的家庭信息给出节能建议',
                            user_id=user_id, conversation_id=conversation_id)

    def _handle_energy_intake_answer(
        self, user_id: str, message: str, conversation_id: str, state: dict,
        intent_result, trace, llm_truly_available: bool = False,
    ) -> "EnhancedAgentResponse":
        """Commit every explicit field before deriving the next unanswered item."""
        from utils.helpers import get_current_datetime
        from agent.energy.intake import ask_question, intake_reply_control, parse_intake_patch, compute_intake_queue
        from agent.energy.household_store import load_profile, save_profile
        from agent.energy.personalization import resolve_profile, remember_confirmed
        from agent.energy.delegation import get_delegation_level
        from agent.profile_commit import record_commit

        intake = state.get('energy_intake') or {}
        queue = list(intake.get('queue') or [])
        index = intake.get('index', 0)
        index = index if isinstance(index, int) and index >= 0 else 0
        collected = dict(intake.get('collected') or {})
        field = queue[index] if index < len(queue) else None
        control = intake_reply_control(field, message)
        patch = parse_intake_patch(message, field, self._parse_household_hints(message))
        can_save = self._trusted_tool_context(user_id)['delegation_level'] != 3
        profile, _ = resolve_profile(user_id, self.profile_manager.get_profile(user_id, refresh=True), load_profile(user_id))
        if not can_save:
            profile = self._merge_household_hints(profile, state.get('household_preview') or {})
        if patch:
            profile = self._merge_household_hints(profile, patch)
            saved = False
            if can_save:
                try:
                    saved = remember_confirmed(self.profile_manager, user_id, profile, patch, source_text=message)
                except Exception:
                    _log.exception('Intake fact commit failed')
                fresh = self.profile_manager.get_profile(user_id, refresh=True)
                record_commit(trace, updated_fields=list(patch), saved=saved, revision=fresh.get('updated_at'))
                if saved:
                    try:
                        save_profile(user_id, profile)
                    except Exception:
                        _log.exception('Household snapshot refresh failed; canonical facts are committed')
                else:
                    return EnhancedAgentResponse(message='这次补充未能保存，待问项没有推进，请稍后重试。',
                        conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                        personalization_info={'energy_intake_active': True}, trace=trace.to_dict())
            collected.update(patch)
            if not can_save:
                state.setdefault('household_preview', {}).update(patch)

        if control == 'skip' or field is None:
            remaining = [f for f in queue[index:] if f in compute_intake_queue(profile) and f not in collected]
            if can_save and remaining and not self._remember_declined_intake_fields(user_id, remaining, status='skipped'):
                record_commit(trace, saved=False)
                return EnhancedAgentResponse(message='停止补充的状态暂未保存，请重试；不会把缺失值当作已知数值。',
                    conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                    personalization_info={'energy_intake_active': True}, trace=trace.to_dict())
            if can_save and remaining:
                record_commit(trace, updated_fields=['intake.' + f for f in remaining],
                              revision=self.profile_manager.get_profile(user_id, refresh=True).get('updated_at'))
            state.pop('energy_intake', None)
            state['expected_slot'] = None
            from agent.routing.dialogue_act import clear as clear_dialogue_act
            clear_dialogue_act(state)
            return self._handle_energy_planning(user_id, self._energy_task_message(state, user_id, conversation_id),
                conversation_id, intent_result, llm_truly_available=llm_truly_available, trace=trace, auto_intake=False,
                apply_message_hints=False, profile_overlay=state.get('household_preview') if not can_save else None)

        if control == 'unknown' and field not in patch:
            if can_save and not self._remember_declined_intake_fields(user_id, [field], status='unknown'):
                record_commit(trace, saved=False)
                return EnhancedAgentResponse(message='这项的跳过状态暂未保存，请稍后重试。',
                    conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                    personalization_info={'energy_intake_active': True}, trace=trace.to_dict())
            collected[field] = None
            if can_save:
                record_commit(trace, updated_fields=['intake.' + field],
                              revision=self.profile_manager.get_profile(user_id, refresh=True).get('updated_at'))

        if not patch and control != 'unknown':
            # A top-level extraction may have already saved a previously queued field.
            remaining = [f for f in queue[index:] if f in compute_intake_queue(profile) and f not in collected]
            if remaining and remaining[0] == field:
                from agent.run_context import mark_waiting_for_user
                mark_waiting_for_user(user_id, conversation_id)
                from agent.energy.intake import energy_disambiguation_question
                return EnhancedAgentResponse(message='这条信息还不能作为该项数值。\n\n'
                    + energy_disambiguation_question(field)
                    + '（也可以补充其他已知字段，或回复「够了」。）',
                    conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                    personalization_info={'energy_intake_active': True}, trace=trace.to_dict())
        prefix = ('已保存这次补充的家庭信息。\n\n' if patch and can_save else
                  '收到，仅用于本次预览，不保存到画像。\n\n' if patch else
                  '了解，这项先跳过。\n\n')
        return self._next_intake_response(user_id, conversation_id, state, queue, index, collected,
            intent_result, trace, llm_truly_available, prefix=prefix)

    def _remember_declined_intake_field(self, user_id: str, field: str) -> bool:
        return self._remember_declined_intake_fields(user_id, [field], status='unknown')

    def _remember_declined_intake_fields(self, user_id: str, fields: list, status='unknown') -> bool:
        """Canonical commit decides success; a stale derived snapshot is recoverable."""
        from agent.energy.household_store import load_profile, save_profile
        from agent.energy.personalization import resolve_profile, remember_intake_status
        from agent.energy.delegation import get_delegation_level
        try:
            if self._trusted_tool_context(user_id)['delegation_level'] == 3:
                return False
            profile, _ = resolve_profile(user_id, self.profile_manager.get_profile(user_id, refresh=True), load_profile(user_id))
            if not remember_intake_status(self.profile_manager, user_id, profile, fields, status):
                return False
            try:
                save_profile(user_id, profile)
            except Exception:
                _log.exception('Declined-state snapshot refresh failed after canonical commit')
            return True
        except Exception:
            _log.exception('Declined-state commit failed')
            return False

    def _next_intake_response(
        self, user_id: str, conversation_id: str, state: dict, queue: list, index: int,
        collected: dict, intent_result, trace, llm_truly_available: bool, prefix: str = '',
    ) -> 'EnhancedAgentResponse':
        from utils.helpers import get_current_datetime
        from agent.energy.intake import ask_question, compute_intake_queue
        from agent.energy.personalization import resolve_profile
        from agent.energy.household_store import load_profile
        from agent.energy.delegation import get_delegation_level
        intake = state.get('energy_intake') or {}
        profile, _ = resolve_profile(user_id, self.profile_manager.get_profile(user_id, refresh=True), load_profile(user_id))
        overlay = {**(state.get('household_preview') or {}),
                   **{k: v for k, v in collected.items() if v is not None}} if self._trusted_tool_context(user_id)['delegation_level'] == 3 else None
        if overlay:
            profile = self._merge_household_hints(profile, overlay)
        missing = set(compute_intake_queue(profile))
        remaining = [f for f in queue[index:] if f in missing and f not in collected]
        if remaining:
            from agent.run_context import mark_waiting_for_user
            mark_waiting_for_user(user_id, conversation_id)
            state['energy_intake'] = {**intake, 'queue': remaining, 'index': 0, 'collected': collected}
            from agent.routing.dialogue_act import set_slot_filling
            from utils.helpers import get_current_datetime
            set_slot_filling(state, 'energy', remaining[0], attempts=0,
                             asked_at=get_current_datetime(), queue=remaining)
            return EnhancedAgentResponse(message=prefix + ask_question(remaining[0]) + '（可以一次补多项，或回复「够了」。）',
                conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                personalization_info={'energy_intake_active': True, 'remaining_fields': remaining}, trace=trace.to_dict())
        state.pop('energy_intake', None)
        state['expected_slot'] = None
        from agent.routing.dialogue_act import clear as clear_dialogue_act
        clear_dialogue_act(state)
        return self._handle_energy_planning(user_id, self._energy_task_message(state, user_id, conversation_id),
            conversation_id, intent_result, llm_truly_available=llm_truly_available, trace=trace, auto_intake=False,
            apply_message_hints=False, profile_overlay=overlay)

    def _parse_household_hints(self, message: str) -> dict:
        """从用户消息里抽取家庭画像线索(city/人数/费用/电器) — 最佳努力"""
        import re

        hints = {}
        msg = message or ""
        if re.search(r"假如|假设|如果我家|如果有", msg):
            return hints

        # 城市
        try:
            from agent.energy.policies import CITY_TIER_PRICING

            for key, pricing in CITY_TIER_PRICING.items():
                if key == "default":
                    continue
                for alias in pricing.city_aliases:
                    if alias and alias.lower() in msg.lower():
                        hints["city"] = key
                        break
                if "city" in hints:
                    break
        except Exception:
            pass

        # 家庭人数(中文数字/阿拉伯数字 + 口/人)
        cn = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

        def _num(tok):
            if not tok:
                return None
            try:
                return int(tok)
            except (ValueError, TypeError):
                return cn.get(tok)

        m = re.search(r"([一二三四五六七八九十两]|[0-9]+)\s*口", msg)
        if m:
            n = _num(m.group(1))
            if n:
                hints["family_size"] = n
        else:
            m = re.search(r"([一二三四五六七八九十两]|[0-9]+)\s*(?:个)?人", msg)
            if m:
                n = _num(m.group(1))
                if n:
                    hints["family_size"] = n

        # 费用
        m = re.search(r"电费[^\d]{0,4}(\d+(?:\.\d+)?)\s*元?", msg)
        if m:
            hints["monthly_electricity_bill"] = float(m.group(1))
        m = re.search(r"水费[^\d]{0,4}(\d+(?:\.\d+)?)\s*元?", msg)
        if m:
            hints["monthly_water_bill"] = float(m.group(1))
        m = re.search(r"(?:燃气费|煤气费)[^\d]{0,4}(\d+(?:\.\d+)?)\s*元?", msg)
        if m:
            hints["monthly_gas_bill"] = float(m.group(1))

        appliances = ["燃气热水器", "电热水器", "热水器", "空调", "冰箱", "洗衣机", "洗碗机", "燃气灶", "电饭煲", "灯"]
        found, removed = [], []
        device_pattern = "(?:" + "|".join(appliances) + ")"
        negatives = re.findall(r"(?:没有|不用|不使用|无)\s*(" + device_pattern + r"(?:[和、与及\s]+" + device_pattern + r")*)", msg)
        for name in appliances:
            if name == "热水器" and ("电热水器" in msg or "燃气热水器" in msg):
                continue
            if any(name in group for group in negatives):
                removed.append(name)
            elif name in msg:
                # Questions and rejected suggestions are not evidence of ownership.
                clause = next((c for c in re.split(r"[，,。；;]", msg) if name in c), "")
                declarative = bool(re.search(r"(?:有|我家|家里|家中|使用)", clause)) and not re.search(r"(?:有没有|是否有|想买|打算买)", clause)
                device_list = re.sub("|".join(appliances), "", msg)
                list_only = not re.sub(r"[、和与及\s，,。]", "", device_list)
                if declarative or list_only or re.search(r"空调.*?\d{2}\s*度", clause):
                    found.append(name)
        if found: hints["appliances"] = found
        if removed: hints["removed_appliances"] = removed
        if re.search(r"(?:没有|不用|不使用|无)\s*燃气", msg):
            hints["uses_gas"] = False
        elif "燃气灶" in found or "燃气热水器" in found:
            hints["uses_gas"] = True
        if re.search(r"空调.*?(\d{2})\s*度", msg):
            hints["ac_temp_setting"] = int(re.search(r"空调.*?(\d{2})\s*度", msg).group(1))
        # P17 补数:面积 / 淋浴 / 水价(自由补数也能带上这些字段)
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:平|平米|平方米|㎡)", msg)
        if m:
            hints["home_size_sqm"] = float(m.group(1))
        m = re.search(r"(?:淋浴|洗澡|冲凉)[^\d]{0,4}(\d+(?:\.\d+)?)\s*(?:分钟|分)", msg)
        if m:
            hints["shower_minutes"] = float(m.group(1))
        # Field-qualified corrections also work outside the one-question intake.
        m = re.search(r"(?:花洒|淋浴流量)[^\d。！？?]{0,12}(\d+(?:\.\d+)?)\s*(?:升|[Ll])(?:\s*/\s*(?:分|分钟|min))?", msg)
        if m and not re.search(r"多少|[？?]|不知道|不清楚|建议|应该", msg) and 0 < float(m.group(1)) <= 50:
            hints["shower_flow_lpm"] = float(m.group(1))
        m = re.search(r"(?:每周|一周|礼拜)[^\d]{0,4}(\d+(?:\.\d+)?)\s*(?:次|回)", msg)
        if m:
            hints["showers_per_person_week"] = float(m.group(1))
        m = re.search(r"水价[^\d]{0,4}(\d+(?:\.\d+)?)", msg) or \
            re.search(r"(\d+(?:\.\d+)?)\s*元\s*(?:一吨|每吨|/吨)", msg)
        if m:
            hints["water_price_per_m3"] = float(m.group(1))
        feedback_actions = {"washer_full_load": ("满桶洗衣", "满载洗衣"),
                            "water_bathing_shorter": ("缩短洗澡", "缩短淋浴"),
                            "ac_temp_up_1c": ("调高空调温度", "空调升温")}
        for action_id, aliases in feedback_actions.items():
            for alias in aliases:
                if re.search(r"(?:现在可以|愿意尝试|不再).{0,5}" + alias, msg):
                    hints.setdefault("restored_actions", []).append(action_id)
                elif re.search(r"(?:不想|不愿意|不要|不接受).{0,5}" + alias, msg):
                    hints.setdefault("excluded_actions", []).append(action_id)
                elif re.search(r"(?:已经|一直).{0,5}" + alias, msg):
                    hints.setdefault("already_doing", []).append(action_id)
        if "少折腾" in msg: hints["priority"] = "easy"
        elif "舒适" in msg: hints["priority"] = "comfort"
        elif "省钱优先" in msg: hints["priority"] = "money"
        return hints

    def _merge_household_hints(self, profile, hints: dict):
        from agent.energy.personalization import normalize_appliances
        for key in ("city", "family_size", "monthly_electricity_bill", "monthly_water_bill",
                    "monthly_gas_bill", "uses_gas", "priority", "ac_temp_setting",
                    "home_size_sqm", "shower_minutes", "shower_flow_lpm", "showers_per_person_week", "water_price_per_m3"):
            if key in hints:
                setattr(profile, key, hints[key])
        for key in ("already_doing", "excluded_actions"):
            if key in hints:
                setattr(profile, key, list(dict.fromkeys((getattr(profile, key) or []) + hints[key])))
        for key in ("already_doing", "excluded_actions"):
            setattr(profile, key, [a for a in (getattr(profile, key) or []) if a not in hints.get("restored_actions", [])])
        removed = set(hints.get("removed_appliances", []))
        profile.appliances = [a for a in dict.fromkeys((profile.appliances or []) + normalize_appliances(hints.get("appliances", []))) if a not in removed]
        if profile.uses_gas is False:
            profile.appliances = [a for a in profile.appliances if "燃气" not in a]
        profile.confirmed_fields = sorted(set(profile.confirmed_fields or []) | (set(hints) - {"removed_appliances", "restored_actions"}))
        return profile

    def _energy_explain_block(self, warning: str) -> str:
        """把 GUARD 警告转成面向用户的『还缺什么』提示"""
        mapping = {
            "GUARD_NO_APPLIANCES": "我还不知道你家有哪些电器，",
            "GUARD_UNKNOWN_CITY": "我还不确定你在哪个城市（不同城市电价差别较大），",
            "GUARD_ZERO_USAGE": "我还不知道你家的大致水电燃气用量，",
            "GUARD_EXTREME_VALUES": "你给的信息有点超出常规范围，",
        }
        for k, v in mapping.items():
            if k in warning:
                return v
        return "还缺一些信息，"

    def _profile_recommendation_cards(self, user_id):
        try:
            profile = self.profile_manager.get_profile(user_id, refresh=True)
            recommendations = self.recommendation_engine.generate_recommendations(profile, count=2)
            return [{'action': r.action, 'category': r.category, 'reason': r.reason,
                     'carbon_saving': r.estimated_carbon_saving, 'examples': r.examples}
                    for r in recommendations]
        except Exception:
            _log.exception('Personalized recommendation cards failed')
            return []

    def _apply_dynamic_updates(self, user_id: str, analysis: Dict) -> Dict:
        """应用动态更新"""
        updates = {}

        from user_profile.inferred_updates import apply_inferred_learning
        updates.update(apply_inferred_learning(self.profile_manager, user_id, analysis))

        if analysis.get("action_reports"):
            # A self-reported action is neither recommendation acceptance nor a
            # Bayesian trial. Explicit feedback and B1 own those measurements.
            # P4-G 修复:把具体行为(如"骑自行车")写入 action_history,
            # 经 _sync_profile_to_graph 落到画像图谱的 actions 节点(之前只写类型,图谱永远没有具体行为)
            try:
                action_history_updates = [
                    {
                        "action": act.get("action", act.get("type", "")),
                        "context": act.get("original_text", ""),
                        "sentiment": "positive",
                        "type": act.get("type", ""),
                        "source": act.get("source", "chat_inferred"),
                        "confidence": act.get("confidence", 0.5),
                        "observed_at": act.get("observed_at"),
                    }
                    for act in analysis["action_reports"]
                    if act.get("sentiment") == "positive" and act.get("action")
                ]
                if action_history_updates:
                    cur = (
                        self.profile_manager.get_profile(user_id)
                        .get("eco_profile", {})
                        .get("action_history", [])
                    )
                    current_actions = {a.get("action") for a in cur if isinstance(a, dict)}
                    merged = list(cur) + [
                        a for a in action_history_updates if a["action"] not in current_actions
                    ]
                    self.profile_manager.update_eco_profile(user_id, {"action_history": merged})
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning(
                    "[GreenAgent] action_history 写回图谱失败(非致命): %s", e
                )

        return updates

    def _generate_personalized_response(
        self,
        message: str,
        context,
        intent_result,
        rag_context: str,
        personalization: Dict,
        strategy: Dict,
        trace=None,
        on_delta=None,
    ) -> Dict:
        """生成个性化响应

        on_delta 非空时,LLM 回答走真 token 流(逐片回调),返回值仍是全文。
        """
        IntentType = _get_module("intent")[1]

        knowledge_level = personalization.get("knowledge_level", "intermediate")
        knowledge_level_cn = personalization.get("knowledge_level_chinese", "了解")

        # 尝试使用LLM生成响应
        llm_response = None
        if self.use_llm and self.response_generator:
            llm_step = trace.start("llm", "结合最近对话、画像和参考资料生成回答") if trace is not None else None
            try:
                # P4-H: 注入工作记忆(per-user 跨 session 的 workspace)
                working_memory_text = ""
                try:
                    from memory.working import get_working_memory

                    wm = get_working_memory()
                    working_memory_text = wm.snapshot_for_prompt(context.user_id or context.user_profile.get("user_id", "anonymous"),
                        conversation_id=getattr(context, 'conversation_id', None))
                except Exception:
                    pass
                llm_response = self.response_generator.generate_with_llm(
                    message,
                    context,
                    rag_context,
                    working_memory=working_memory_text,
                    on_delta=on_delta,
                )
            except Exception as e:
                print(f"LLM生成失败，回退到模板: {e}")
            if trace is not None:
                degraded = not llm_response or "已回退到离线测试回复" in llm_response
                trace.finish(llm_step, {"summary": "模型回答已生成。" if not degraded else "模型不可用，回答已降级。"},
                             status="done" if not degraded else "error")

        if llm_response:
            return {"message": llm_response, "suggestions": [], "response_type": "llm_generated",
                    "cacheable": "已回退到离线测试回复" not in llm_response}

        if trace is not None:
            trace.add("llm", "LLM 不可用,使用本地模板", status="skipped")
        # 回退到模板生成
        base_response = self.response_generator.generate_response(message, context)

        # P6.S.5: 不再 dump 整个 RAG 内容(可能超长且不相关),只取前 N 字精华
        RAG_PREVIEW_CHARS = 800  # 截断长度,避免模板返 5KB 文档原文

        if rag_context:
            if intent_result.intent == IntentType.KNOWLEDGE_QUERY:
                prefix = "根据我的知识库，"
                if knowledge_level == "beginner":
                    prefix += "让我用简单的话解释：\n\n"
                else:
                    prefix += "\n\n"
                # 只取首 N 字 + 略去的提示
                rag_preview = rag_context[:RAG_PREVIEW_CHARS]
                if len(rag_context) > RAG_PREVIEW_CHARS:
                    rag_preview += "\n...(更多内容见下方参考资料)"
                main_content = f"{rag_preview}\n\n{base_response['message']}"
            elif intent_result.intent == IntentType.ADVICE_REQUEST:
                prefix = f"结合你的情况（{knowledge_level_cn}水平，{strategy.get('behavior_stage', '意向')}阶段），"
                rag_preview = rag_context[:RAG_PREVIEW_CHARS]
                main_content = f"{base_response['message']}\n\n相关知识参考：\n{rag_preview}"
            else:
                prefix = ""
                main_content = base_response["message"]
        else:
            prefix = self._generate_prefix(intent_result, personalization)
            main_content = base_response["message"]

        suffix = self._generate_suffix(intent_result, personalization)

        response_parts = []
        if prefix:
            response_parts.append(prefix)
        response_parts.append(main_content)
        if suffix:
            response_parts.append(suffix)

        return {
            "message": "\n\n".join(response_parts),
            "suggestions": base_response.get("suggestions", []),
            "response_type": base_response.get("response_type", "general"),
            "cacheable": False,
        }

    def _generate_prefix(self, intent_result, personalization: Dict) -> str:
        """生成响应前缀"""
        IntentType = _get_module("intent")[1]
        basic_summary = personalization.get("basic_info_summary", "")
        confirmed_interests = personalization.get("confirmed_interests", [])

        if intent_result.intent == IntentType.GREETING:
            if personalization.get("conversation_count", 0) == 0:
                return "你好！很高兴认识你！"
            else:
                return f"欢迎回来！{basic_summary}，我们继续聊吧！"

        if confirmed_interests and len(confirmed_interests) > 0:
            interest_str = "、".join(confirmed_interests[:2])
            return f"我记得你关注{interest_str}，"

        return ""

    def _generate_suffix(self, intent_result, personalization: Dict) -> str:
        """生成响应后缀"""
        IntentType = _get_module("intent")[1]
        behavior_stage = personalization.get("behavior_stage", "意向")

        if intent_result.intent in [IntentType.KNOWLEDGE_QUERY, IntentType.ADVICE_REQUEST]:
            stage_tips = {
                "无意向": "从小事开始，一起加油！",
                "意向": "有什么想法吗？我可以帮你分析！",
                "准备": "准备行动了吗？有什么问题随时问！",
                "行动": "继续坚持！你的努力很棒！",
                "维持": "你是低碳达人！有什么新想法吗？",
            }
            return stage_tips.get(behavior_stage, "")

        return ""

    # ========== 基础聊天 (保持向后兼容) ==========

    def _handle_daily_action(self, user_id, message, conversation_id, trace=None):
        """按画像挑**一条**今天就能做的日常低碳小行动(2026-10 内测反馈)。

        与「家庭节能方案」严格区分:这里只给一条,数据来自
        PersonalizedRecommendationEngine 的日常行动库(带难度/减碳量/理由),
        不做设备清单评估、不出 HTML 报告、不启动补数问卷。
        """
        from utils.helpers import get_current_datetime

        profile = {}
        try:
            profile = self.profile_manager.get_profile(user_id, refresh=True) or {}
        except Exception:
            _log.exception('daily_action: 读取画像失败,按通用画像推荐')

        recommendations = []
        try:
            recommendations = self.recommendation_engine.generate_recommendations(
                profile, context={"message": message}, count=1
            )
        except Exception:
            _log.exception('daily_action: 推荐引擎调用失败')

        def _done(reply, suggestions):
            return EnhancedAgentResponse(
                message=reply,
                conversation_id=conversation_id,
                intent="advice_request",
                timestamp=get_current_datetime(),
                suggestions=suggestions,
                recommendations=self._profile_recommendation_cards(user_id),
                personalization_info={"understanding": {"daily_action": True}},
                trace=trace.to_dict() if trace is not None else [],
            )

        if not recommendations:
            return _done(
                "我这边暂时没能从你的画像里挑出合适的行动。你可以先说说更在意省电、省水还是出行,我再给你一条今天就能做的。",
                ["帮我省电", "帮我省水", "出行怎么更低碳"],
            )

        top = recommendations[0]
        lines = [f"🏅 最适合你的低碳行动：{top.action}", ""]
        if top.reason:
            lines.append(f"为什么适合你：{top.reason}")
        meta = []
        if top.difficulty:
            meta.append(f"难度 {top.difficulty}")
        if top.estimated_carbon_saving:
            meta.append(f"约减碳 {top.estimated_carbon_saving}")
        if meta:
            lines.append("｜".join(meta))
        if top.examples:
            lines.append("可以这样做：" + "；".join(list(top.examples)[:2]))
        lines.append("")
        lines.append("想要更多就直接说「再来一条」,或者告诉我想按省电/省水/出行方向挑。")
        return _done("\n".join(lines), ["再来一条", "换一个方向", "帮我做一份家庭节能方案"])

    def _build_itinerary_carbon_block(self, city):
        """Report each reference boundary separately; never rank unlike inventories."""
        from agent.travel.carbon import assess_route_carbon
        groups = {}
        for mode in ('高铁', '飞机', '自驾', '公交', '地铁', '步行', '骑行'):
            try:
                result = assess_route_carbon(mode, 1.0, city)
            except Exception:
                continue
            value = result.get('carbon_kg')
            if value is None:
                continue
            boundary = result.get('carbon_boundary') or 'direct_operation'
            unit = result.get('carbon_factor_unit') or 'kgCO2/人·km（直接运行）'
            source = result.get('carbon_factor_source') or ''
            key = (boundary, unit, source)
            groups.setdefault(key, []).append((mode, value))
        if not groups:
            return ''
        lines = ['**单位距离碳排参考（按核算边界分组）**']
        for (boundary, unit, source), rows in groups.items():
            lines.append('')
            lines.append('口径：' + boundary + '；单位：' + unit)
            for mode, value in rows:
                lines.append(f'- {mode}：{value:g}')
            if source:
                lines.append('来源：' + source)
                lines.append('适用：2018年北京历史交通情景，2020年公开；其他地区为未校准的迁移参考，不是目的城市本地因子。')
        lines.append('不同边界、年份和适用地区的数值不能直接排序或相加。步行与骑行的直接运行0不代表生命周期0。')
        lines.append('行程距离未知，未估算总量；以上参考不代表实际减排。')
        return '\n'.join(lines)

    def _handle_itinerary_advice(self, user_id, message, conversation_id, request, *, cancel_event=None, trace=None, wiki_context=None, user_location=None):
        """Compatibility entry; city itineraries use the common domain lifecycle."""
        from agent.domain_execution import DomainInvocation, run_domain
        from agent.travel.handler import ItineraryHandler, ItineraryServices
        from agent.travel.road_continuation import resolve_continuation
        from agent.travel.scenic import ArrivalPlanningTool
        state_store = getattr(self, '_dialogue_store', None)
        profile_manager = getattr(self, 'profile_manager', None)
        generator = getattr(self, 'response_generator', None)
        services = ItineraryServices(
            load_state=state_store.load if state_store is not None else None,
            load_profile=lambda uid: profile_manager.get_profile(uid, refresh=True),
            load_history=self._recent_conversation_history,
            generate_candidate=getattr(generator, 'generate_with_llm', None) if getattr(self, 'use_llm', False) else None,
            carbon_block=self._build_itinerary_carbon_block,
            response_factory=AgentResponse, logger=_log,
            load_continuation=lambda reference: resolve_continuation(state_store.path, user_id, conversation_id, reference),
            current_location=user_location,
            route_tool_factory=lambda point, budget: ArrivalPlanningTool(point, budget),
        )
        return run_domain(ItineraryHandler(services, request), DomainInvocation(
            user_id, conversation_id, message, trace, cancel_event, wiki_context))

    def _handle_travel_planning(self, user_id, message, conversation_id, intent_result, user_city=None, user_location=None, *, cancel_event=None, trace=None, wiki_context=None):
        """Resolve the authoritative travel task and delegate its domain phases."""
        from agent.domain_execution import DomainInvocation, run_domain
        from agent.travel.request import parse_travel_request
        from agent.travel.itinerary import request_for_task
        from agent.travel.route_handler import RouteHandler, RouteServices, RouteOptions
        store = getattr(self, '_dialogue_store', None)
        state = store.load(user_id, conversation_id) if store else {}
        request = request_for_task(state, message, user_id=user_id, conversation_id=conversation_id) or parse_travel_request(message)
        context = current_run()
        cancel_event = cancel_event if cancel_event is not None else context.cancel_event if context is not None else None
        if request.kind == 'itinerary':
            return self._handle_itinerary_advice(user_id, message, conversation_id, request,
                cancel_event=cancel_event, trace=trace, wiki_context=wiki_context, user_location=user_location)
        services = RouteServices(tool_factory=lambda: _get_module('tools')(), response_factory=AgentResponse,
            increment_count=self._increment_conversation_count, save_turn=self._save_conversation, logger=_log)
        return run_domain(RouteHandler(services, request, RouteOptions(user_city, user_location)),
            DomainInvocation(user_id, conversation_id, message, trace, cancel_event, wiki_context))

    # ========== 出行澄清问卷(P18) ==========

    def _pending_intake_suffix(self, state) -> str:
        """插话之后,把还在等答案的那一项再问一遍(出行/节能通用)。"""
        return self._pending_travel_intake_suffix(state) or self._pending_energy_intake_suffix(state)

    def _pending_energy_intake_suffix(self, state) -> str:
        """节能补数问卷还在等某个字段时,返回把话题接回来的追问尾巴。"""
        intake = state.get('energy_intake')
        if not isinstance(intake, dict):
            return ''
        queue = [field for field in (intake.get('queue') or []) if isinstance(field, str)]
        if not queue:
            return ''
        index = intake.get('index', 0)
        index = index if isinstance(index, int) and 0 <= index < len(queue) else 0
        try:
            from agent.energy.intake import ask_question
            question = ask_question(queue[index])
        except Exception:
            return ''
        if not question:
            return ''
        return '\n\n接着刚才的问题：\n\n' + question

    def _pending_travel_intake_suffix(self, state) -> str:
        """出行澄清还在等某个槽位时,返回把话题接回来的追问尾巴。

        用户在问卷进行中插了一句别的问题(例如「我在哪」),答完之后要把还没问完的
        那一项再问一次,否则这趟行程就断在那儿了(2026-11-20 线上会话)。
        """
        intake = state.get('travel_intake')
        if not isinstance(intake, dict):
            return ''
        queue = [field for field in (intake.get('queue') or []) if isinstance(field, str)]
        if not queue:
            return ''
        try:
            from agent.travel.intake import ask_question
            from agent.travel.state import request_state_for_task

            task = (state.get('task_envelopes') or {}).get('travel') or {}
            request_state = request_state_for_task(task) if task else {}
            question = ask_question(queue[0], request_state, remaining=len(queue))
        except Exception:
            return ''
        if not question:
            return ''
        return '\n\n接着刚才的问题：\n\n' + question

    def _handle_travel_intake(self, user_id, message, conversation_id, state, intent_result, trace=None):
        """出行澄清:关键槽位缺失时一次一问,补齐(或跳过)后再出方案。

        返回响应对象表示本轮只提问;返回 None 表示继续走正常行程规划。
        答案写回本会话的出行任务信封,不是永久画像;解析不出的回答只重问,不猜。
        """
        from agent.routing.dialogue_act import clear as clear_dialogue_act
        from agent.routing.dialogue_act import set_slot_filling
        from agent.travel.intake import (MAX_INTAKE_ATTEMPTS, apply_values,
                                         ask_question, bucket_values, compute_queue,
                                         disambiguation_question, harvest_slots,
                                         has_plan, intake_auto_enabled, is_skip_message,
                                         is_trip_request, parse_answer, slot_ordinal)
        from agent.travel.state import request_state_for_task
        store = getattr(self, '_dialogue_store', None)
        get_current_datetime = _get_module("helpers")[1]
        intake = state.get('travel_intake')
        intake = intake if isinstance(intake, dict) else None
        task = (state.get('task_envelopes') or {}).get('travel') or {}
        request_state = request_state_for_task(task) if task else {}
        if intake is not None:
            queue = [field for field in (intake.get('queue') or []) if isinstance(field, str)]
            collected = dict(intake.get('collected') or {})
            if is_skip_message(message):
                # 用户明说跳过:立刻结束问卷,按已有条件出方案。
                state.pop('travel_intake', None)
                clear_dialogue_act(state)
                if request_state.get('kind') != 'itinerary':
                    # 城市行程被跳过时按当天 1 日给出方案,标为兜底假设而不是用户确认。
                    from agent.travel.intake import city_of
                    city = city_of(request_state)
                    if city:
                        task = apply_values(task, {'days': 1}, request=request_state,
                                            source='assumption')
                        state.setdefault('task_envelopes', {})['travel'] = task
                        if store is not None:
                            store.save(user_id, conversation_id, state)
                if trace is not None:
                    trace.add('plan', '出行条件澄清', {'summary': '用户要求跳过澄清,直接出方案。'})
                return None
            from agent.travel.intake import starts_another_trip
            intake_city = intake.get('city') or request_state.get('city') or ''
            if starts_another_trip(message, {'city': intake_city}):
                # 改目的地 = 新的一趟行程:旧问卷作废,这一轮交给正常规划路径。
                state.pop('travel_intake', None)
                clear_dialogue_act(state)
                if store is not None:
                    store.save(user_id, conversation_id, state)
                if trace is not None:
                    trace.add('plan', '出行条件澄清', {'summary': '用户改为另一趟行程,结束当前澄清。'})
                return None
            values = parse_answer(message, queue or None, request_state,
                                  current=queue[0] if queue else None)
            buckets = bucket_values(values)
            restated = []
            if not buckets:
                # 用户可能是在重说已经记下的条件(例如又说了「1天」),或者补了别的槽位。
                # 按全部槽位再读一遍:认下来,别让它掉进「没接住」的循环里。
                extra = bucket_values(parse_answer(message, None, request_state))
                restated = [name for name in extra if name in collected]
                buckets = {name: bucket for name, bucket in extra.items() if name not in collected}
            known_keys = {name: set(bucket or {}) for name, bucket in collected.items()}
            for field, bucket in buckets.items():
                collected[field] = {**(collected.get(field) or {}), **bucket}
            if buckets:
                merged = {key: value for bucket in collected.values() for key, value in bucket.items()}
                task = apply_values(task, merged, request=request_state)
                state.setdefault('task_envelopes', {})['travel'] = task
                if store is not None:
                    store.save(user_id, conversation_id, state)
            remaining = [field for field in queue if not collected.get(field)]
            if remaining:
                attempts = int(intake.get('attempts') or 0) + (0 if buckets else 1)
                if attempts >= MAX_INTAKE_ATTEMPTS:
                    # 反复答不上来就不再追问:按默认假设出方案,别把用户困在问卷里。
                    state.pop('travel_intake', None)
                    clear_dialogue_act(state)
                    defaults = {'days': 1} if not request_state.get('days') else {}
                    if defaults:
                        task = apply_values(task, defaults, request=request_state,
                                            source='assumption')
                        state.setdefault('task_envelopes', {})['travel'] = task
                        if store is not None:
                            store.save(user_id, conversation_id, state)
                    if trace is not None:
                        trace.add('plan', '出行条件澄清', {'summary': '连续无法解析回答,停止追问并按假设出方案。'})
                    return None
                now = get_current_datetime()
                state['travel_intake'] = {'queue': remaining, 'collected': collected,
                                          'attempts': attempts,
                                          'updated_at': now}
                set_slot_filling(state, 'travel', remaining[0], attempts=attempts,
                                 asked_at=now, queue=remaining,
                                 question_no=slot_ordinal(remaining[0]))
                question = ask_question(remaining[0], request_state, remaining=len(remaining))
                same_slot = bool(queue) and remaining and remaining[0] == queue[0]
                if buckets or restated:
                    fresh = [name for name in buckets
                             if any(key not in known_keys.get(name, set())
                                    for key in (buckets[name] or {}))]
                    if fresh:
                        filled = '、'.join(_SLOT_LABELS.get(name, name) for name in fresh)
                        lead = f'好，{filled}我记下了。'
                    elif restated:
                        names = '、'.join(_SLOT_LABELS.get(name, name) for name in restated)
                        lead = f'{names}我这边记着呢（还是按之前说的）。'
                    else:
                        lead = ''
                    tail = '这一项还是：\n\n' if same_slot else '下一项：\n\n'
                    reply = lead + tail + question
                else:
                    # 没接住就给具体候选(见 disambiguation_question),别把原题重发一遍。
                    reply = ('这句我没接住，先不猜。\n\n'
                             + disambiguation_question(remaining[0], request_state))
                if trace is not None:
                    trace.add('plan', '出行条件澄清', {'summary': '本轮补齐出行条件：' + str(remaining[0]),
                                                        'remaining': len(remaining)})
                return self._travel_intake_response(reply, user_id, conversation_id, intent_result, state)
            state.pop('travel_intake', None)
            clear_dialogue_act(state)
            if trace is not None:
                trace.add('plan', '出行条件已补齐', {'summary': '关键条件已确认,开始生成行程方案。'})
            return None
        if not intake_auto_enabled():
            return None
        if not is_trip_request(request_state, message):
            return None
        if has_plan(task, request_state):
            # 这趟已经出过方案:不再重复开问卷,用户可以随时改条件(走更新路径)。
            return None
        harvested = harvest_slots(message, request_state)
        harvested = {key: value for key, value in harvested.items()
                     if not request_state.get(key)}
        if harvested and task.get('request_state'):
            # 第一句话里已经说清楚的条件直接记账,不再当成假设,也不再问一遍。
            task = apply_values(task, harvested, request=request_state)
            state.setdefault('task_envelopes', {})['travel'] = task
            request_state = request_state_for_task(task)
            if store is not None:
                store.save(user_id, conversation_id, state)
        if request_state.get('days'):
            # 用户已经给出行程规模(例如「南京2日游」),按已给条件直接出方案,
            # 缺项在方案里标成「规划假设(待确认)」。
            return None
        queue = compute_queue(request_state)
        if not queue:
            return None
        now = get_current_datetime()
        from agent.travel.intake import city_of
        state['travel_intake'] = {'queue': queue, 'collected': {}, 'attempts': 0,
                                  'updated_at': now, 'city': city_of(request_state)}
        from agent.routing.dialogue_act import set_slot_filling
        set_slot_filling(state, 'travel', queue[0], attempts=0, asked_at=now, queue=queue,
                         question_no=slot_ordinal(queue[0]))
        question = ask_question(queue[0], request_state, remaining=len(queue))
        intro = ('收到，帮你把这趟行程安排明白。先确认几个关键条件（一次问一个；'
                 '随时回「跳过」我就按默认假设直接给方案）：\n\n')
        if trace is not None:
            trace.add('plan', '出行条件澄清', {'summary': '关键条件缺失,先逐项确认再出方案。',
                                                'remaining': len(queue)})
        return self._travel_intake_response(intro + question, user_id, conversation_id, intent_result, state)

    def _travel_intake_response(self, message, user_id, conversation_id, intent_result, state):
        from agent.run_context import mark_waiting_for_user
        mark_waiting_for_user(user_id, conversation_id)
        get_current_datetime = _get_module("helpers")[1]
        queue = list((state.get('travel_intake') or {}).get('queue') or [])
        return EnhancedAgentResponse(message=message, conversation_id=conversation_id,
                                     intent='travel_planning', timestamp=get_current_datetime(),
                                     suggestions=['跳过，直接给方案'],
                                     personalization_info={'travel_intake_active': True,
                                                           'travel_intake_queue': queue})

    def chat(self, user_id: str, message: str, conversation_id: str = None) -> "AgentResponse":
        """处理用户对话（基础版）"""
        IntentRecognizer, IntentType, IntentResult = _get_module("intent")
        ResponseGenerator, ResponseContext = _get_module("response")
        get_current_datetime = _get_module("helpers")[1]

        conversation_id = self._manage_conversation(user_id, conversation_id)
        conversation = self.active_conversations[conversation_id]
        # turn_count 由 ConversationStore.get_or_create 在复用会话时递增(store 是唯一所有者),
        # 这里不再手动 +1,避免双倍计数。
        conversation.last_updated = get_current_datetime()

        intent_result = self.intent_recognizer.recognize(message)

        # P6.S.3: 出行规划走工具调用(高德地图 + 天气 + 碳排对比)
        if intent_result.intent == IntentType.TRAVEL_PLANNING:
            return self._handle_travel_planning(user_id, message, conversation_id, intent_result)

        if self.web_searcher and self.web_searcher.is_realtime_query(message):
            realtime_response = self.web_searcher.get_realtime_response(message)

            self._update_memories(
                user_id, conversation_id, message, intent_result, realtime_response
            )
            self._increment_conversation_count(user_id)

            return AgentResponse(
                message=realtime_response,
                conversation_id=conversation_id,
                intent="realtime_query",
                suggestions=["给我更多低碳生活建议", "推荐一些环保行动"],
                timestamp=get_current_datetime(),
            )

        retrieved_knowledge = self._retrieve_knowledge(message, intent_result)
        user_profile = self.profile_manager.get_profile(user_id)
        recent_memories = self._get_recent_memories(user_id)
        conversation_history = self._recent_conversation_history(conversation_id)

        context = ResponseContext(
            user_profile=user_profile,
            conversation_history=conversation_history,
            retrieved_knowledge=retrieved_knowledge,
            recent_memories=recent_memories,
            intent_type=intent_result.suggested_response_type,
            user_id=user_id,
            conversation_id=conversation_id,
        )

        # P6.S.5: 优先用 LLM(若可用),失败回退到模板
        response_data = None
        if self.use_llm and self.response_generator:
            try:
                rag_context_str = (
                    "\n".join(k.get("content", "")[:500] for k in retrieved_knowledge[:3])
                    if retrieved_knowledge
                    else ""
                )
                # P6.S.5 final: 强制 MockLLMClient(若 .env 启 LLM_MOCK 或 server 启动时设过)
                # 直接构造 MockLLMClient 跳过工厂,避免 _build_prompt + llm.chat hang
                if os.getenv("LLM_MOCK", "auto").strip().lower() in ("true", "1", "yes", "on"):
                    from llm.client import MockLLMClient

                    mock = MockLLMClient()
                    # 用 RAG 摘要作为 system context
                    last_user_msg = message
                    augmented_msg = (
                        f"{last_user_msg}\n\n[知识库参考资料]:\n{rag_context_str[:1000]}"
                    )
                    mock_resp = mock.chat([{"role": "user", "content": augmented_msg}])
                    llm_text = (
                        mock_resp.content if hasattr(mock_resp, "content") else str(mock_resp)
                    )
                else:
                    llm_text = self.response_generator.generate_with_llm(
                        message, context, rag_context_str
                    )
                if llm_text and llm_text.strip():
                    response_data = {
                        "message": llm_text,
                        "suggestions": [],
                        "knowledge_refs": [k.get("title", "") for k in retrieved_knowledge[:3]],
                        "response_type": "llm_generated",
                    }
            except Exception as e:
                print(f"[P6.S.5] LLM 失败,回退模板: {e}", flush=True)

        if not response_data:
            response_data = self.response_generator.generate_response(message, context)

        profile_updates = self._update_memories(
            user_id, conversation_id, message, intent_result, response_data["message"]
        )
        self._update_user_profile(user_id, intent_result, profile_updates)

        # P4-B.1: 接入记忆整合器(短→长)
        try:
            from memory.consolidation import get_consolidator

            consolidator = get_consolidator()
            consolidator.update_conversation_activity(conversation_id)
            consolidator.update_message_count(conversation_id, count=2)
            consolidator.consolidate(user_id, conversation_id)
        except Exception as e:
            import logging

            logging.getLogger(__name__).warning("[GreenAgent] 记忆整合失败(非致命): %s", e)

        return AgentResponse(
            message=response_data["message"],
            conversation_id=conversation_id,
            intent=intent_result.intent.value,
            suggestions=response_data["suggestions"],
            knowledge_refs=response_data["knowledge_refs"],
            memory_hints=recent_memories,
            profile_updates=profile_updates,
            timestamp=get_current_datetime(),
        )

    # ========== 辅助方法 ==========

    def _manage_conversation(self, user_id: str, conversation_id: str = None,
                             start_new: bool = False) -> str:
        """管理对话会话(委托给 ConversationStore 单例)

        start_new=True(且未显式指定 conversation_id)时强制开新会话,用于「+ 新对话」。
        """
        memory = getattr(self, "short_term_memory", None)
        if memory is not None:
            from agent.understanding import DialogueStateStore
            store = getattr(self, "_dialogue_store", None)
            if store is None:
                store = self._dialogue_store = DialogueStateStore()
            if not conversation_id and not start_new:
                owned = [(cid, md) for cid, md in memory.metadata.items() if md.get("user_id") == user_id]
                if owned:
                    conversation_id = max(owned, key=lambda item: item[1].get("last_activity", ""))[0]
                else:
                    conversation_id = store.latest_conversation_id(user_id)
            owner = memory.metadata.get(conversation_id, {}).get("user_id")
            known = conversation_id in memory.metadata
            if known and (owner != user_id) and not (owner is None and store.load(user_id, conversation_id)):
                from agent.conversation_store import ConversationOwnershipError
                raise ConversationOwnershipError("无权使用其他账号的对话")
        ctx = (self.conversation_store.new_conversation(user_id) if start_new and not conversation_id
               else self.conversation_store.get_or_create(user_id, conversation_id))
        if memory is not None:
            # 绑定会话归属:历史对话列表按 user_id 过滤,不绑定就永远列不出该会话(2026-10)
            memory.set_conversation_user(ctx.conversation_id, user_id)
        return ctx.conversation_id

    def _retrieve_knowledge(self, query: str, intent_result) -> List[Dict]:
        """检索知识库"""
        results = self.knowledge_manager.search(query, top_k=3)
        return results

    # ===== 2026-10 内测:联网最新资讯(修「抓取时间新、内容却是 2024 年的」)=====

    # 命中这些词说明用户在问"现在/最近",本地存档答不了,值得联网一次。
    _TIME_SENSITIVE_HINTS = (
        "最新", "最近", "近期", "今年", "本月", "这个月", "这周", "当前", "现在",
        "动态", "新闻", "进展", "新政策", "新政", "刚发布", "有没有新", "有什么新",
    )
    # 不同来源对"发布日期"的叫法不一致,挨个试。
    _DATE_META_KEYS = ("published_at", "publish_date", "date", "published", "update_time")
    # 本地资料超过这么久没更新,就认为"陈旧",联网兜底。
    _STALE_AFTER_DAYS = 90.0
    # 允许联网的意图:纯闲聊/反馈/行为上报不必花这次配额。
    _LIVE_SEARCH_INTENTS = ("KNOWLEDGE_QUERY", "QUESTION", "ADVICE_REQUEST")

    def _looks_time_sensitive(self, message: str) -> bool:
        msg = message or ""
        return any(hint in msg for hint in self._TIME_SENSITIVE_HINTS)

    @classmethod
    def _parse_loose_date(cls, raw):
        """尽量从各种日期写法里解出 datetime;解不出返回 None(不猜)。"""
        if not raw:
            return None
        text = str(raw).strip()[:32]
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d",
                    "%Y/%m/%d", "%Y年%m月%d日", "%Y-%m", "%Y"):
            try:
                return datetime.strptime(text[:len(fmt) + 2].strip(), fmt)
            except ValueError:
                continue
        import re as _re
        m = _re.search(r"(20\d{2})[-/年](\d{1,2})[-/月]?(\d{1,2})?", text)
        if m:
            try:
                return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))
            except ValueError:
                return None
        return None

    @classmethod
    def _latest_rag_age_days(cls, rag_results) -> Optional[float]:
        """本地召回里最新一条资料的"发布至今"天数;一条都拿不到日期则 None。"""
        newest = None
        for r in rag_results or []:
            meta = getattr(r, "metadata", None) or {}
            for key in cls._DATE_META_KEYS:
                dt = cls._parse_loose_date(meta.get(key))
                if dt and (newest is None or dt > newest):
                    newest = dt
        if newest is None:
            return None
        return (datetime.now() - newest).total_seconds() / 86400.0

    def _live_search_section(self, message: str, rag_results, intent_result, trace) -> str:
        """需要时联网检索一次,返回可拼进 rag_context 的「最新资讯」小节(否则空串)。

        失败/无 key 一律降级:不抛异常,也不编造条目。
        """
        if (os.environ.get("LIVE_SEARCH_ENABLED", "true").strip().lower()
                in ("0", "false", "no", "off")):
            return ""
        intent_raw = getattr(intent_result, "intent", None)
        intent_name = str(getattr(intent_raw, "name", None) or intent_raw or "").upper()
        if not any(k in intent_name for k in self._LIVE_SEARCH_INTENTS):
            return ""
        age = self._latest_rag_age_days(rag_results)
        stale = (not rag_results) or age is None or age > self._STALE_AFTER_DAYS
        if not (self._looks_time_sensitive(message) or stale):
            return ""

        from agent.tools.extended import LiveSearchTool

        if not LiveSearchTool.has_key():
            # 没配 key 就明说,不让用户以为"这就是最新的"。
            trace.add("live_search", "跳过联网检索(未配置 TAVILY_API_KEY)", status="skipped")
            return ("[🌐 联网检索未启用] 本机未配置 TAVILY_API_KEY,"
                    "以下内容全部来自本地知识库存档,可能不是最新,请以官方原文为准。")

        step = trace.start("live_search", "联网检索最新资讯")
        result = LiveSearchTool().execute(query=message, max_results=5, topic="news")
        data = result.data if isinstance(result.data, dict) else {}
        items = data.get("results") or []
        if not items:
            trace.finish(step, {"summary": result.error or "联网检索没有返回结果。"}, status="error")
            return ""
        lines = []
        for i, item in enumerate(items, 1):
            when = f"({item['published_date']})" if item.get("published_date") else ""
            lines.append(f"[联网 {i}]{when} {item['title']}\n  {item['content'][:240]}\n  原文: {item['url']}")
        trace.finish(step, {"summary": f"联网检索到 {len(items)} 条最新资讯。", "hits": len(items)})
        return ("\n".join(lines)
                + "\n\n[引用规则] 以上为联网实时结果,引述时必须带上「原文」链接和发布日期;"
                  "拿不到日期就不要声称是最近发布的。")

    def _resolve_current_location(
        self, user_id: str, conversation_id: str = None, message: str = ""
    ) -> str:
        """P6.S.22: 3 层 fallback 解析用户当前位置

        优先级:
          1) 浏览器(前端 navigator.geolocation 上报)
          2) 用户画像 default city(basic_info.region)
          3) IP 反查(ip-api.com,带进程内缓存)
          失败兜底:北京

        Returns: 城市名字符串(高德地理编码能解析的形式)
        """
        try:
            from utils.geolocate import best_location

            geo = best_location(handler=self, user_id=user_id)
            if geo and geo.city:
                return geo.city
        except Exception as e:
            import logging

            logging.getLogger(__name__).debug("[P6.S.22] resolve location: %s", e)
        return "北京"

    def _get_recent_memories(self, user_id: str) -> List[str]:
        """获取用户最近的记忆(P6.S.18: 100 字符,含类型 + 重要度)"""
        memories = []
        long_term_memories = self.long_term_memory.get_recent_memories(user_id, limit=3)
        for m in long_term_memories:
            content = m.get("content", "")
            memories.append(
                f"[{m.get('type', 'memory')} | 重要度:{m.get('importance', 0.5):.2f}] {content[:100]}"
            )
        return memories

    def _recall_memories(self, query: str, user_id: str, limit: int = 5) -> List[Dict[str, Any]]:
        """真正的"记忆召回"(P4-B.4)

        策略:
        1) 语义检索:用 query 调 search_memories(LIKE 关键词匹配)
        2) 时间回填:不足 limit 时补 get_recent_memories
        3) 去重(按 memory id),按 importance desc 排序

        Args:
            query: 当前用户消息
            user_id: 用户 ID
            limit: 返回上限

        Returns:
            记忆 dict 列表(含 id, type, content, importance, tags)
        """
        semantic: List[Dict[str, Any]] = []
        if query and query.strip():
            try:
                semantic = self.long_term_memory.search_memories(user_id, query, limit=limit)
            except Exception:
                semantic = []
        if len(semantic) >= limit:
            return semantic[:limit]

        # 时间回填
        try:
            recent = self.long_term_memory.get_recent_memories(user_id, limit=limit * 2)
        except Exception:
            recent = []
        seen = {m.get("id") for m in semantic if m.get("id") is not None}
        for m in recent:
            if m.get("id") in seen:
                continue
            semantic.append(m)
            seen.add(m.get("id"))
            if len(semantic) >= limit:
                break
        return semantic[:limit]

    def _update_memories(
        self, user_id, conversation_id, user_message, intent_result, response_message
    ):
        """更新记忆系统"""
        updates = {}

        saved = self.short_term_memory.add_messages(conversation_id, [
            {'role': 'user', 'content': user_message, 'metadata': {'intent': intent_result.intent.value}},
            {'role': 'assistant', 'content': response_message, 'metadata': {'intent': intent_result.intent.value}},
        ], user_id=user_id)
        updates['conversation_commit'] = {'status': 'saved' if saved else 'failed', 'saved': bool(saved)}

        key_info = self._extract_key_info(user_message, intent_result)

        if key_info:
            self.long_term_memory.add_memory(
                user_id=user_id,
                content=key_info["content"],
                memory_type=key_info["type"],
                importance=key_info.get("importance", 0.5),
            )
            updates["new_memory"] = key_info["type"]

        return updates

    def _extract_key_info(self, message: str, intent_result) -> Optional[Dict]:
        """提取关键信息用于记忆"""
        IntentType = _get_module("intent")[1]

        if intent_result.intent == IntentType.ACTION_REPORT:
            return {
                "content": f"用户报告: {message[:100]}",
                "type": "action_report",
                "importance": 0.7,
            }
        elif intent_result.intent == IntentType.ADVICE_REQUEST:
            return {
                "content": f"用户感兴趣: {message[:100]}",
                "type": "interest",
                "importance": 0.6,
            }
        elif intent_result.intent == IntentType.FEEDBACK:
            return {"content": f"用户反馈: {message[:100]}", "type": "feedback", "importance": 0.8}
        return None

    def _update_user_profile(self, user_id: str, intent_result, updates: Dict):
        """更新用户画像"""
        IntentType = _get_module("intent")[1]

        if intent_result.intent == IntentType.KNOWLEDGE_QUERY:
            self.profile_manager.record_interaction(user_id, "question")
        elif intent_result.intent == IntentType.ACTION_REPORT:
            self.profile_manager.record_interaction(user_id, "action")
        elif intent_result.intent == IntentType.FEEDBACK:
            self.profile_manager.record_interaction(user_id, "feedback")

        self.profile_manager.update_conversation_count(user_id)

    def _increment_conversation_count(self, user_id: str):
        """增加对话轮次"""
        self.profile_manager.update_conversation_count(user_id)

    def _save_conversation(self, conversation_id, user_id, user_message, assistant_message, *, assistant_metadata=None):
        """保存完整一轮；只有真实事务成功才返回True。"""
        from agent.conversation_commit import conversation_writes_deferred
        if conversation_writes_deferred(user_id, conversation_id):
            return False  # Enhanced wrapper commits the final text, including notices.
        append = getattr(self.short_term_memory, 'add_messages', None)
        if callable(append):
            return append(conversation_id, [{"role": "user", "content": user_message},
                                           {"role": "assistant", "content": assistant_message,
                                            "metadata": assistant_metadata or {}}], user_id=user_id)
        md = self.short_term_memory.metadata.setdefault(conversation_id, {})
        md["user_id"] = user_id
        md.setdefault("message_count", 0)
        md.setdefault("created_at", datetime.now().isoformat())
        first = self.short_term_memory.add_message(conversation_id, "user", user_message)
        second = self.short_term_memory.add_message(conversation_id, "assistant", assistant_message,
                                                    metadata=assistant_metadata or {})
        return first is True and second is True

    @staticmethod
    def _trusted_tool_context(user_id, *, city=None, location=None):
        """Only host state can grant identity, location or persistence permission."""
        from copy import deepcopy
        try:
            from agent.energy.delegation import get_delegation_level
            level = get_delegation_level(user_id, strict=True)
        except Exception:
            level = 3
            _log.warning('Tool delegation unavailable; using preview-only permission')
        return {'user_id': user_id, 'city': city or '', 'location': deepcopy(location or {}),
                'delegation_level': level}

    def _tool_context_for_turn(self, user_id, conversation_id, *, city=None, location=None):
        """Project this session's validated task into every tool/Skill entry."""
        context = (self._trusted_tool_context(user_id) if city is None and location is None else
                   self._trusted_tool_context(user_id, city=city, location=location))
        context = dict(context)
        context['conversation_id'] = conversation_id
        store = getattr(self, '_dialogue_store', None)
        if store is not None and conversation_id:
            from agent.travel.state import tool_context_for_task
            task = tool_context_for_task(store.load(user_id, conversation_id),
                                         user_id=user_id, conversation_id=conversation_id)
            if task is not None:
                context['travel_task'] = task
                context['task_id'] = task['task_id']
                context['task_version'] = task['version']
        return context

    def _context_pack_for_turn(self, user_id, conversation_id, message, profile, *, wiki=None, knowledge=None,
                               domain='general', include_memories=True):
        """Shared bounded data contract; a fresh session cannot inherit an old task."""
        from agent.context_pack import build_context_pack
        from agent.routing.task_context import task_prompt_message
        from user_profile.domains import profile_memory_context
        store = getattr(self, '_dialogue_store', None)
        task = None
        if store is not None and conversation_id:
            task = task_prompt_message(store.load(user_id, conversation_id), domain,
                                       user_id=user_id, conversation_id=conversation_id)
        working = ''
        try:
            from memory.working import get_working_memory
            working = get_working_memory().snapshot_for_prompt(user_id, conversation_id=conversation_id)
        except Exception:
            _log.warning('Working context unavailable for this turn')
        memories = []
        if include_memories:
            try:
                memories = self._recall_memories(message, user_id, limit=3)
            except Exception:
                _log.warning('Long-term context unavailable for this turn')
        return build_context_pack(user_id=user_id, conversation_id=conversation_id, task=task,
                                  working_memory=working, memories=memories,
                                  profile=profile_memory_context(profile), wiki=wiki, knowledge=knowledge)

    def get_conversation_history(self, conversation_id: str) -> List[Dict]:
        """获取对话历史"""
        return self.short_term_memory.get_conversation_history(conversation_id)

    def _recent_conversation_history(self, conversation_id: str, keep_turns: int = 3) -> List[Dict]:
        """Shared bounded history: full rounds and sourced older user constraints."""
        memory = getattr(self, "short_term_memory", None)
        if memory is None or not conversation_id:
            return []
        keep_last_n = max(1, int(keep_turns)) * 2
        reader = getattr(memory, 'get_archived_history', None)
        owner = (getattr(memory, 'metadata', {}).get(conversation_id) or {}).get('user_id')
        history = (reader(conversation_id, user_id=owner) if callable(reader) and owner
                   else memory.get_conversation_history(conversation_id, limit=max(50, keep_last_n)))
        return self._compact_history(history, keep_last_n=keep_last_n)

    def _compact_history(self, history: List[Dict], keep_last_n: int = 6) -> List[Dict]:
        """Use the same pair-aware 1600-token contract as every prompt entry."""
        from agent.context_compactor import prepare_history
        return prepare_history(history, keep_turns=max(1, (int(keep_last_n) + 1) // 2))

    def get_user_profile(self, user_id: str) -> Dict[str, Any]:
        """获取用户画像"""
        return self.profile_manager.get_profile(user_id, refresh=True)

    def get_personalization_context(self, user_id: str) -> Dict[str, Any]:
        """获取个性化上下文"""
        return self.profile_manager.get_personalization_context(user_id)

    def get_user_stats(self, user_id: str) -> Dict:
        """获取用户统计信息"""
        profile = self.profile_manager.get_profile(user_id)
        memories = self.long_term_memory.get_preferences(user_id)
        learned = self.dynamic_updater.get_learned_interests(user_id)

        return {
            "user_id": user_id,
            "conversation_count": profile.get("statistics", {}).get("total_conversations", 0),
            "message_count": profile.get("statistics", {}).get("total_messages", 0),
            "questions_asked": profile.get("statistics", {}).get("questions_asked", 0),
            "actions_completed": len(profile.get("eco_profile", {}).get("completed_actions", [])),
            "learned_interests": learned,
            "preferences": memories,
            "engagement_level": self._calculate_engagement(profile),
        }

    def _calculate_engagement(self, profile: Dict) -> str:
        """计算用户参与度"""
        stats = profile.get("statistics", {})
        # 只对数值字段求和，排除字典类型的 topic_interactions
        numeric_fields = [
            "total_conversations",
            "total_messages",
            "questions_asked",
            "actions_reported",
            "feedback_given",
            "suggestions_accepted",
            "suggestions_rejected",
        ]
        total = sum(stats.get(field, 0) for field in numeric_fields)

        if total < 5:
            return "low"
        elif total < 20:
            return "medium"
        else:
            return "high"

    def get_knowledge_stats(self) -> Dict[str, Any]:
        """获取知识库统计

        P6.S.23 修复: 此前 `total_documents` 来自 `KnowledgeManager.documents`
        (内存静态 KB,可能 0);前端用户看到"知识条目=0"以为是 RAG 数字。
        现在优先用 RAG 向量库的 vector_store_count,前端展示的"知识条目"
        才是用户实际能召回的语料数。
        """
        stats = self.knowledge_manager.get_stats()
        # 静态 markdown 文件数(用于 P1 的"知识库文件数"展示)
        stats["knowledge_base_files"] = stats.get("total_documents", 0)

        if self.rag_enabled and self.rag_engine:
            try:
                rag_stats = self.rag_engine.get_stats()
                stats["rag_enabled"] = True
                stats["rag_stats"] = rag_stats
                # P6.S.23: 主数字用 RAG 实际块数(150 doc),而不是 0 的内存 KB
                stats["total_documents"] = rag_stats.get("unique_chunk_count", max(
                    rag_stats.get("vector_store_count", 0), rag_stats.get("bm25_doc_count", 0)
                ))
                stats["unique_chunk_count"] = stats["total_documents"]
            except Exception as e:
                # Bug12: ChromaDB collection 丢失/异常时降级,不让 /api/knowledge/stats 500
                import logging
                logging.getLogger(__name__).warning(
                    "[GreenAgent] RAG stats 失败(降级返回静态 KB): %s", e
                )
                stats["rag_enabled"] = False
                stats["rag_error"] = str(e)[:200]
                # 保持 total_documents = 静态 KB 文档数(已从 knowledge_manager 拿)
        else:
            stats["rag_enabled"] = False
        return stats

    def get_rag_stats(self) -> Dict:
        """获取 RAG 统计信息"""
        if not self.rag_enabled or not self.rag_engine:
            return {"enabled": False, "message": "RAG 功能未启用"}
        return self.rag_engine.get_stats()

    def reset_conversation(self, conversation_id: str):
        """重置对话(委托给 ConversationStore)"""
        self.conversation_store.remove(conversation_id)

    def export_user_data(self, user_id: str) -> Dict[str, Any]:
        """导出用户数据"""
        profile = self.profile_manager.get_profile(user_id)
        memories = self.long_term_memory.get_all_memories(user_id)
        preferences = self.long_term_memory.get_preferences(user_id)
        learned_interests = self.dynamic_updater.get_learned_interests(user_id)
        return {
            "profile": profile,
            "memories": memories,
            "preferences": preferences,
            "learned_interests": learned_interests,
            "export_time": datetime.now().isoformat(),
        }


if __name__ == "__main__":
    from pathlib import Path

    project_root = Path(__file__).parent.parent.parent

    agent = GreenAgent(knowledge_base_path=str(project_root / "knowledge_base"), enable_rag=True)

    user_id = agent.register_user(
        {"age_group": "26-35", "region": "北京", "interests": ["低碳出行", "节能减排"]}
    )
    print(f"\n注册成功，用户ID: {user_id}")

    onboarding = agent.start_onboarding(user_id)
    print(f"\n引导流程: {onboarding}")

    response = agent.chat_enhanced(user_id, "什么是碳中和？")
    print(f"\n助手: {response.message}")
    print(f"\n个性化信息: {response.personalization_info}")
    print(f"\n推荐: {response.recommendations}")
