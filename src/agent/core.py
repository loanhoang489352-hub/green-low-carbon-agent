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
import re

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
from agent.provider_runtime import RUN_STOP_ERRORS
from agent.turn_runtime import PolicyViolation, call, drive, invoke, runtime
from agent.commands import idempotent_agent_command
from agent import turn_memory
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

        from user_profile.registration import registration_profile
        profile = registration_profile(
            user_id, account_id, user_info,
            knowledge_level=self._estimate_knowledge_level(user_info) if user_info else "intermediate",
            communication_style=self._detect_communication_style(user_info) if user_info else "balanced",
        )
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

    @staticmethod
    def _travel_report_followup_requested(message: str) -> bool:
        """Recognize a short request for the existing report, never a new trip."""
        import re

        if not isinstance(message, str) or not 0 < len(message.strip()) <= 100:
            return False
        request = re.sub(r'\s+', '', message).lower()
        if not re.search(r'报告|report', request):
            return False
        if re.search(r'家庭|节能|电费|燃气|用水', request) and not re.search(r'出行|行程|路线', request):
            return False
        if re.search(r'重新规划|重新查询|重查|(?:改|换)(?:成|为|到|去|路线|目的地|起点|终点)|'
                     r'新增|添加|删掉|删除|途经|经停|目的地|起点|终点|'
                     r'第[一二三四五六七八九十\d]+站|从.{1,30}到|去.{1,30}的', request):
            return False
        return bool(re.search(r'html|网页|离线|下载|导出|出行|行程|路线|低碳|'
                              r'刚才|之前|上次|已有|这份|那份|这个|那个', request))

    @staticmethod
    def _saved_travel_report_url(info, user_id):
        """Return only a live report in the current owner's travel report tree."""
        import re
        from pathlib import Path
        from paths import REPORTS_DIR
        if (not isinstance(info, dict) or info.get('travel_stage') != 'confirmed'
                or not isinstance(user_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', user_id)):
            return None
        url = info.get('html_report_url')
        if not isinstance(url, str):
            return None
        match = re.fullmatch(r'/api/reports/by-user/' + re.escape(user_id) +
                             r'/(\d{4})/(0[1-9]|1[0-2])/(travel_plan_\d{8}_\d{6}_[0-9a-f]{14}\.html)', url)
        if not match:
            return None
        try:
            path = Path(REPORTS_DIR).resolve() / 'by-user' / user_id
            report = path.joinpath(*match.groups())
            if report.resolve(strict=True) == report and report.is_file() and report.stat().st_size > 0:
                return url
        except (OSError, RuntimeError, ValueError):
            return None
        return None

    def _existing_travel_report_response(self, user_id: str, message: str,
                                         conversation_id: str, trace):
        """Reattach only the latest owned, complete and public travel snapshot."""
        if not self._travel_report_followup_requested(message):
            return None
        import re
        from agent.travel.presentation import presentation_snapshot, rehydrate_presentation
        from utils.helpers import get_current_datetime

        def unavailable(reason):
            trace.add('travel_planning', '已有出行报告不可恢复', {'summary': reason}, status='error')
            return EnhancedAgentResponse(message=reason, conversation_id=conversation_id,
                                         intent='travel_planning', timestamp=get_current_datetime(),
                                         trace=trace.to_dict())

        memory = getattr(self, 'short_term_memory', None)
        reader = getattr(memory, 'get_archived_history', None)
        if not callable(reader):
            return unavailable('历史出行报告暂时无法读取，请稍后重试。')
        try:
            history = reader(conversation_id, user_id=user_id)
        except LookupError:
            return unavailable('本会话没有可恢复的出行报告。请先规划路线，再生成 HTML 报告。')
        except RuntimeError:
            return unavailable('历史出行报告暂时无法读取，请稍后重试。')

        source_index = None
        for index in range(len(history) - 1, -1, -1):
            item = history[index]
            view = (item.get('metadata') or {}).get('presentation')
            if item.get('role') != 'assistant' or not isinstance(view, dict):
                continue
            tool = view.get('tool_result') or {}
            if not isinstance(tool, dict) or tool.get('request_kind') == 'energy':
                continue
            itinerary = tool.get('itinerary')
            if isinstance(itinerary, dict) and itinerary.get('history_scope') == 'public_days':
                continue  # A read-only redisplay is not a newly delivered full report.
            source_index = index
            break
        if source_index is None:
            return unavailable('本会话没有可恢复的出行报告。请先规划路线，再生成 HTML 报告。')
        source = history[source_index]['metadata']['presentation']
        pack_run = getattr(trace, 'pack_report_run', None)
        if pack_run:
            saved = history[source_index]['metadata'].get('pack_turn') or {}
            if saved.get('run') != pack_run or not saved.get('route_source'):
                return unavailable('没有找到本次技能包确认的原始路线，未使用其他行程。')
        if source.get('schema_version') != 1:
            return unavailable('此前出行报告的保存格式无法读取，请重新规划。')
        status = source.get('presentation_status')
        if status == 'omitted_private_location':
            # Only use the phase recorded on this same owned message. Do not
            # recover coordinates or substitute a different historical report.
            info = history[source_index]['metadata'].get('personalization')
            phase = info.get('travel_stage') if isinstance(info, dict) else None
            if phase in ('intake', 'choosing'):
                return unavailable('当时还在补充或核对方案，尚未形成可下载的正式报告。'
                                   '请先查看行程卡上的待确认项。为保护隐私，实时位置未保存，'
                                   '如需重查路线，请填写公开出发站或重新授权定位。')
            return unavailable('此前方案使用了实时当前位置；为保护定位隐私，未保存可恢复的报告。请重新规划。')
        # A later route revision without a new validated result supersedes the
        # old report. Do not silently present that stale route as the new one.
        for item in history[source_index + 1:]:
            if item.get('role') == 'user' and isinstance(item.get('content'), str):
                if self._travel_report_followup_requested(item['content']):
                    continue
                if (re.search(r'第[一二两三四五六七八九十\d]+天.{0,12}(?:改|换|更正|去)|'
                              r'确认第[一二两三四五六七八九十\d]+天第|我选择住宿候选', item['content'])
                        or any(word in item['content'] for word in ('改路线', '换路线', '改目的地', '换目的地',
                        '改起点', '换起点', '重新规划', '新增站', '添加站', '删掉站', '删除站', '途经'))):
                    return unavailable('此后路线有修改，旧报告不再对应当前方案。请先完成新路线规划。')
        meta = history[source_index]['metadata']
        saved_url = self._saved_travel_report_url(meta.get('personalization'), user_id)

        def attach_original():
            trace.add('travel_planning', '找到本会话原始出行报告',
                      {'summary': '已核对原报告归属和文件，未重新查询路线。'}, status='done')
            return EnhancedAgentResponse(
                message='已找到这次行程的原始图文报告。点击下方报告链接即可查看。未重新查询实时路线，请在出发前核对班次和价格。',
                conversation_id=conversation_id, intent='travel_planning', timestamp=get_current_datetime(),
                personalization_info={'travel_stage': 'confirmed', 'html_report_url': saved_url},
                trace=trace.to_dict())

        if status == 'omitted_size_limit':
            from agent.travel.public_plan import archived_day_map
            db = getattr(getattr(self, '_dialogue_store', None), 'path', None)
            if archived_day_map(db, user_id, conversation_id, meta):
                if saved_url:
                    return attach_original()
                return unavailable('历史中保留了已核验的分日地图，原图文报告链接暂时不可用。可回复“查看行程地图”。')
            return unavailable('原方案超出历史展示上限，暂时无法从这条记录核对完整的行程报告。')
        if status:
            return unavailable('此前出行报告未完整保存，请重新规划。')
        tool = source.get('tool_result')
        if not isinstance(tool, dict) or tool.get('request_kind') not in ('route', 'itinerary'):
            return unavailable('本会话没有可恢复的出行报告。请先规划路线，再生成 HTML 报告。')
        checked = rehydrate_presentation(presentation_snapshot({'intent': 'travel_planning', 'tool_result': tool}))
        if not isinstance(checked, dict) or checked.get('presentation_status'):
            return unavailable('此前出行报告未通过完整性或隐私检查，请重新规划。')
        result = checked.get('tool_result')
        if not isinstance(result, dict) or result.get('code') or result.get('error') or result.get('presentation_status'):
            return unavailable('此前出行方案未完成校验，请先完成或重新规划。')
        if result.get('travel_stage') in ('intake', 'choosing'):
            return unavailable('这份出行方案还有待确认或核对的内容，请先完成方案再生成报告。')
        if result['request_kind'] == 'route':
            from agent.travel.plan_check import check_plan
            check = check_plan(result)
            selected = result.get('recommended') or {}
            explicit = (result.get('travel_stage') == 'confirmed' and isinstance(selected, dict)
                        and result.get('confirmed_choice_id') and result['confirmed_choice_id'] == selected.get('choice_id')
                        and check.recommended_index in check.eligible_indexes
                        and check.problems == ('recommendation_not_highest_scored',))
            if (not isinstance(result.get('origin'), str) or not result['origin'].strip()
                    or not isinstance(result.get('destination'), str) or not result['destination'].strip()
                    or not isinstance(result.get('routes'), list) or not result['routes']
                    or (check.status != 'complete' and not explicit)):
                return unavailable('此前出行方案未完成校验，请先完成或重新规划。')
        else:
            itinerary = result.get('itinerary')
            if not isinstance(itinerary, dict):
                return unavailable('此前行程未完整保存，请重新规划。')
            from agent.travel.selection import first_pending_stop
            if first_pending_stop(itinerary):
                return unavailable('此前行程仍有待确认景点，请先在对话卡片中确认所有站点。')
            if itinerary.get('hotel_choice_required') and not (itinerary.get('selected_hotel') or {}).get('id'):
                return unavailable('此前行程的住宿候选尚未选择，请先在对话卡片中确认。')
            coverage = itinerary.get('coverage') or {}
            if (not isinstance(itinerary.get('days'), list) or not itinerary['days']
                    or not isinstance(coverage, dict) or coverage.get('partial') is not False
                    or coverage.get('status') != 'verified'):
                return unavailable('此前行程未完成地点与道路核验，请先完成或重新规划。')

        if saved_url and result.get('travel_stage') == 'confirmed':
            return attach_original()
        result['travel_stage'] = 'confirmed'
        trace.add('travel_planning', '复用本会话已核验的出行报告',
                  {'summary': '已读取同账号同会话的展示快照；未重新查询实时路线。'}, status='done')
        return EnhancedAgentResponse(
            message='已找回本会话的出行方案，原 HTML 报告链接暂不可用。未重新查询实时路线，出发前请复核班次、天气与价格。',
            conversation_id=conversation_id, intent='travel_planning',
            timestamp=get_current_datetime(), tool_result=result,
            personalization_info={'travel_stage': 'confirmed'}, trace=trace.to_dict(),
        )

    def _existing_itinerary_routes_response(self, user_id: str, message: str,
                                            conversation_id: str, trace):
        """Show already observed itinerary legs after a scoped view request."""
        import re
        from agent.travel.presentation import presentation_snapshot, rehydrate_presentation
        from utils.helpers import get_current_datetime

        request = re.sub(r'\s+', '', message or '')
        if not 0 < len(request) <= 80 or re.search(
                r'重新规划|重新查询|改路线|改目的地|换目的地|增加|添加|删除|途经|从.{1,30}到|去.{1,30}的', request):
            return None
        from agent.travel.itinerary import confirmed_trip_review
        focus = {}
        review = confirmed_trip_review(getattr(self, '_dialogue_store', None), message,
                                       user_id=user_id, conversation_id=conversation_id, focus_out=focus)
        if review:
            trace.add('travel_planning', '核对已确认行程',
                      {'summary': '复用本会话当前行程的公开地点和用时，没有更新行程或重查路线。'}, status='done')
            response = EnhancedAgentResponse(message=review, conversation_id=conversation_id, intent='travel_planning',
                                             timestamp=get_current_datetime(), trace=trace.to_dict())
            response._reference_focus = focus
            return response
        trip_map = r'(?:请|帮我|请帮我)?(?:查看|打开|展示|显示|看看)(?:一下)?(?:刚才的|这次的|我的|这次)?行程的?地图[。！!？?]*'
        explicit = bool(re.fullmatch(trip_map, request) or re.search(r'(?:查看|打开|展示|显示).*(?:这条|当前|已有|所有|全部|每段|每条).*(?:路线|地图)|'
                                  r'按钮.*查看这条路线.*(?:点不开|打不开|没反应)', request))
        all_short = bool(re.fullmatch(r'所有|全部|全都|都|所有路线|全部路线', request))
        if not explicit and not all_short:
            return None
        reader = getattr(getattr(self, 'short_term_memory', None), 'get_archived_history', None)
        if not callable(reader):
            return None
        try:
            history = reader(conversation_id, user_id=user_id)
        except (LookupError, RuntimeError):
            return None
        assistants = [item for item in history if item.get('role') == 'assistant']
        last_assistant = (assistants[-1].get('content') or '') if assistants else ''
        if all_short and not re.search(r'哪条路线|哪一条路线|哪个路段|哪段路线', last_assistant):
            return None
        latest = next((index for index in range(len(history)-1, -1, -1)
                       if history[index].get('role') == 'assistant'
                       and isinstance((history[index].get('metadata') or {}).get('presentation'), dict)), None)
        if latest is None or len(history) - latest > 8:
            return None
        for item in history[latest+1:]:
            if item.get('role') != 'user':
                continue
            phrase = re.sub(r'\s+', '', item.get('content') or '')
            if not (re.fullmatch(trip_map, phrase) or self._travel_report_followup_requested(phrase)
                    or re.fullmatch(r'所有|全部|全都|都|所有路线|全部路线', phrase)
                    or re.search(r'(?:查看|打开|展示|显示).*(?:这条|当前|已有|所有|全部|每段|每条).*(?:路线|地图)|'
                                 r'按钮.*查看这条路线.*(?:点不开|打不开|没反应)', phrase)):
                return None
        meta = history[latest]['metadata']
        snapshot = meta['presentation']
        if snapshot.get('presentation_status') == 'omitted_size_limit':
            from agent.travel.public_plan import archived_day_map
            db = getattr(getattr(self, '_dialogue_store', None), 'path', None)
            snapshot = archived_day_map(db, user_id, conversation_id, meta)
        if not snapshot or snapshot.get('schema_version') != 1 or snapshot.get('presentation_status'):
            return None
        source = snapshot.get('tool_result')
        if not isinstance(source, dict) or source.get('request_kind') != 'itinerary':
            return None
        safe = presentation_snapshot({'intent': 'travel_planning', 'tool_result': source})
        if not isinstance(safe, dict) or safe.get('presentation_status'):
            return None
        result = safe.get('tool_result') or {}
        days = (result.get('itinerary') or {}).get('days') or []
        if not isinstance(days, list):
            return None
        verified = sum(1 for day in days if isinstance(day, dict)
                       for leg in day.get('legs') or [] if isinstance(leg, dict)
                       and any(isinstance(route, dict) and route.get('polyline')
                               for route in leg.get('routes') or []))
        if not verified:
            return None
        coverage = (result.get('itinerary') or {}).get('coverage') or {}
        expected = coverage.get('legs_requested')
        scope = f'目前已查询 {verified}/{expected} 段道路。' if type(expected) is int and expected >= verified else f'目前已查询 {verified} 段道路。'
        if (result.get('itinerary') or {}).get('history_scope') == 'public_days':
            scope += '仅展示上次确认的公共景点和相邻路段，不含首程、酒店或返程，未重新查询。'
        trace.add('travel_planning', '展示已有行程道路',
                  {'summary': '复用同账号同会话已保存的路线展示快照；未重新查询地图。'}, status='done')
        return EnhancedAgentResponse(
            message='已重新展示这次行程中可查看的路线。' + scope +
                    '点每段的交通方案可切换，点“查看这条路线”会滚动到地图；尚未查到的路段不会画成路线。',
            conversation_id=conversation_id, intent='travel_planning',
            timestamp=get_current_datetime(), tool_result=result, trace=trace.to_dict(),
        )

    # ========== 个性化聊天 (RAG + 推荐) ==========

    @idempotent_agent_command
    @serialized_user_turn
    @scoped_agent_run
    def chat_enhanced(
        self, user_id: str, message: str, conversation_id: str = None, trace=None, user_city=None,
        user_location=None, start_new: bool = False, on_delta=None, cancel_event=None, plan_action=None,
        command_id=None, command_fingerprint=None, locale: str = None, context_sources=None,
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
        trace.trip_sources = context_sources
        bind_run_journal(state_store, trace)
        scheduler = runtime(trace)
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
        history = invoke('memory.history', self._history_for_turn, conversation_id, message, user_id)
        from agent.context_compactor import history_metrics
        from agent.context_budget import current_plan as _context_plan
        _budget_plan = _context_plan()
        trace.finish(memory_step, {"summary": f"已载入最近 {len(history)} 条对话消息，供本轮理解和回答使用。",
                                   **history_metrics(history, before, budget_tokens=_budget_plan.history_budget_tokens),
                                   "context_budget": _budget_plan.summary()})
        try:
            from agent.conversation_commit import defer_conversation_writes
            from server.stream_runs import continuation_history
            fragment = continuation_history(user_id, conversation_id)
            blocked_fragment = bool(fragment and turn_memory.visible_history(user_id, fragment) != fragment)
            with defer_conversation_writes(user_id, conversation_id):
                if blocked_fragment:
                    from agent.run_context import mark_waiting_for_user
                    from utils.helpers import get_current_datetime
                    mark_waiting_for_user(user_id, conversation_id)
                    response = EnhancedAgentResponse(
                        message='无法安全读取中断前的内容。请重新说明想继续处理的问题。',
                        conversation_id=conversation_id, intent='unknown',
                        timestamp=get_current_datetime(), trace=trace.to_dict())
                elif getattr(trace, "pack_request", None):
                    from agent.pack_turn import execute_pack
                    response = execute_pack(self, user_id, conversation_id, message, trace,
                        before, user_city, user_location, plan_action, cancel_event)
                elif plan_action is not None or fragment:
                    response = None
                else:
                    response = invoke('report.restore', self._existing_travel_report_response, user_id, message, conversation_id, trace)
                if response is None and plan_action is None and not fragment:
                    response = invoke('route.restore', self._existing_itinerary_routes_response, user_id, message, conversation_id, trace)
                if response is None:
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
            info['runtime'] = scheduler.finish(response)
            info['profile_commit'] = receipt
            if receipt['updated_fields']:
                response.profile_updates = {**(getattr(response, 'profile_updates', None) or {}),
                                            'updated_fields': receipt['updated_fields']}
            state_store = getattr(self, '_dialogue_store', None)
            if state_store is not None:
                dialogue = state_store.load(user_id, conversation_id)
                info.update(turn_memory.turn_receipt(trace, dialogue, user_id, conversation_id))
                decision = dialogue.get('last_decision')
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
                from server.stream_runs import trim_overlap
                visible = turn_memory.visible_history(user_id, fragment) if fragment and not blocked_fragment else []
                saved_question, saved_reply = message, response.message
                if len(visible) == 2 and visible == fragment:
                    # Keep the original question in history, not the transport's
                    # instruction. Never republish withdrawn text or replay actions.
                    saved_question = visible[0]['content']
                    prefix = visible[1]['content']
                    excerpt = '（前文节选）' if len(prefix) == 4000 else ''
                    saved_reply = excerpt + prefix + trim_overlap(prefix, saved_reply)
                expected = [("user", saved_question), ("assistant", saved_reply)]
                if current == before or [(m.get("role"), m.get("content")) for m in current[-2:]] != expected:
                    from agent.travel.presentation import presentation_snapshot
                    snapshot = presentation_snapshot(response)
                    from agent.commands import command_metadata, command_result_metadata
                    assistant_metadata = command_metadata()
                    if getattr(response, "_pack_record", None):
                        assistant_metadata["pack_turn"] = response._pack_record
                    # Internal anchor only. Never copy a client field, a prompt or a private address.
                    focus = getattr(response, '_reference_focus', None)
                    if focus and not model_failed_before_save and not fragment:
                        assistant_metadata['reference_focus'] = dict(focus)
                    command_result = command_result_metadata(response, context)
                    assistant_metadata.update(command_result)
                    if public_reference is not None:
                        assistant_metadata['public_plan_ref'] = dict(public_reference)
                    if snapshot is not None:
                        assistant_metadata['presentation'] = snapshot
                    _pub_pers = getattr(response, 'personalization_info', None)
                    if isinstance(_pub_pers, dict) and _pub_pers:
                        try:
                            from server.conversation_archive import _public_personalization
                            _compact_pers = _public_personalization(_pub_pers)
                            if _compact_pers:
                                assistant_metadata['personalization'] = _compact_pers
                        except Exception:
                            pass
                    # A stream stop may win up to this commit boundary. Once the
                    # transaction starts, a late stop must not hide a saved answer.
                    checkpoint_current_run(user_id, conversation_id)
                    begin_commit = getattr(cancel_event, 'begin_commit', None)
                    if begin_commit and not begin_commit():
                        raise JobCancelled()
                    if not assistant_metadata:
                        saved = self._save_conversation(conversation_id, user_id, saved_question, saved_reply) is True
                    else:
                        saved = self._save_conversation(conversation_id, user_id, saved_question, saved_reply,
                            assistant_metadata=assistant_metadata) is True
                else:
                    saved = (public_reference is None or optional_reference((current[-1].get('metadata') or {}).get('public_plan_ref')) == public_reference)
                conversation_receipt = {"status": "saved" if saved else "failed", "saved": saved}
                if saved:
                    try:
                        from memory.session_state import SessionStateStore, state_from_turn
                        dialogue = state_store.load(user_id, conversation_id) if state_store is not None else {}
                        SessionStateStore().replace(user_id, conversation_id,
                            state_from_turn(dialogue, response, user_id, conversation_id))
                    except Exception as error:
                        _log.warning('session_state_projection_failed: %s', type(error).__name__)
                    try:
                        if (user_id and user_id != 'anonymous' and not model_failed_before_save
                                and not fragment
                                and self._trusted_tool_context(user_id)['delegation_level'] != 3):
                            meta = getattr(memory, 'metadata', {}).get(conversation_id) or {}
                            captured = turn_memory.capture_saved_turn(
                                user_id, conversation_id, message, response,
                                getattr(context, 'run_id', None), int(meta.get('message_count') or 0))
                            if captured:
                                info = dict(response.personalization_info)
                                info['memory_recall'] = dict(info.get('memory_recall') or {},
                                    newly_captured=[{'kind': item.get('kind', 'memory')} for item in captured[:3]])
                                response.personalization_info = info
                    except Exception as error:
                        _log.warning('turn_memory_write_failed: %s', type(error).__name__)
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

    @drive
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
        if getattr(trace, 'pack_instructions', '') and (message.strip().startswith("/")
                or str((plan_action or {}).get("type", "")).startswith("energy")):
            from agent.pack_turn import _response
            return _response(conversation_id, '当前正在处理出行，请补充行程，或先结束技能包再使用其他指令。')
        if message.strip().startswith("/"):
            command, _, arguments = message.strip().partition(" ")
            if command == "/energy":
                message = "家庭节能规划 " + arguments
            else:
                return (yield call('command.run', self._handle_command, user_id, message, conversation_id, trace=trace))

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
            invalid = turn_memory.check_action(plan_action, state, user_id, conversation_id)
            if invalid:
                trace.add('review', '任务未变更', {'summary': invalid}, status='error')
                return EnhancedAgentResponse(message=invalid, conversation_id=conversation_id, intent='unknown',
                    timestamp=get_current_datetime(), trace=trace.to_dict())
            try:
                if isinstance(plan_action, dict) and plan_action.get('type') == 'task_resume':
                    from agent.routing.demand import Demand
                    from agent.routing.task_context import task_message
                    from agent.routing.patterns import planning_intent
                    _rdom = plan_action.get('domain')
                    selection_demand = Demand(
                        domain=_rdom, act='plan', relation='resume',
                        intent=planning_intent(_rdom),
                        message=task_message(state, _rdom, message or f'继续{_rdom}', user_id=user_id, conversation_id=conversation_id),
                        rule='task_resume_action',
                    )
                elif isinstance(plan_action, dict) and plan_action.get('type') == 'task_dismiss':
                    from agent.routing.task_stack import cancel_task_frame
                    _ddom = plan_action.get('domain')
                    _next_frame = cancel_task_frame(state, _ddom)
                    store.save(user_id, conversation_id, state)
                    _dom_cn = '家庭节能' if _ddom == 'energy' else '低碳出行'
                    _msg = f'已收起暂存的【{_dom_cn}】任务。' + (f"当前可继续【{'家庭节能' if _next_frame['domain'] == 'energy' else '低碳出行'}】任务。" if _next_frame else '')
                    return EnhancedAgentResponse(message=_msg, conversation_id=conversation_id, intent='feedback',
                        timestamp=get_current_datetime(), trace=trace.to_dict())
                elif isinstance(plan_action, dict) and plan_action.get('type') == 'energy_confirm':
                    from agent.routing.demand import Demand
                    selection_demand = Demand(
                        domain='energy', act='plan', relation='continue',
                        intent='energy_planning', message=message or '确认方案并生成完整家庭节能报告',
                        rule='energy_confirm_action',
                    )
                elif isinstance(plan_action, dict) and plan_action.get('type') == 'travel_route_confirm':
                    from agent.routing.demand import Demand
                    selection_demand = Demand(
                        domain='travel', act='update', relation='continue',
                        intent='travel_planning', message=message or '确认按此方案出发',
                        rule='travel_route_confirm_action',
                        itinerary_change={'op': 'confirm_route', 'mode': plan_action.get('mode')},
                    )
                elif isinstance(plan_action, dict) and plan_action.get('type') == 'travel_roads_continue':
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
        persisted_history = self._history_for_turn(conversation_id, message, user_id)
        # An empty view after a retraction must also replace stale routing text.
        state["recent"] = persisted_history
        from server.stream_runs import continuation_history
        from agent.routing.references import resolve as resolve_reference
        reference = None
        if plan_action is None and not report_reply and not continuation_history(user_id, conversation_id):
            reference = resolve_reference(state, message, getattr(self, 'short_term_memory', None),
                                          user_id=user_id, conversation_id=conversation_id,
                                          visible=turn_memory.visible_history)
        if reference and reference.answer:
            if reference.waiting:
                from agent.run_context import mark_waiting_for_user
                mark_waiting_for_user(user_id, conversation_id)
            rule = 'reference_' + reference.kind
            trace.add('intent', '核对本次追问的对象',
                      {'summary': '需要你指定对象，任务没有改变。' if reference.waiting else
                                  '仅查看已确认的记录，未重新查询或更改任务。', 'rule': rule})
            response = EnhancedAgentResponse(
                message=reference.answer, conversation_id=conversation_id,
                intent='unknown' if reference.waiting else 'travel_planning',
                personalization_info={'understanding': {'rule': rule,
                    'act': 'clarify' if reference.waiting else 'explain', 'source':'rules'}},
                timestamp=get_current_datetime(), trace=trace.to_dict())
            response._reference_focus = reference.focus
            return response
        previous_assistant_message = (
            persisted_history[-1].get('content')
            if persisted_history and persisted_history[-1].get('role') == 'assistant'
            else None
        )
        from user_profile.conversation_facts import contextual_family_size
        contextual_family = contextual_family_size(message, previous_assistant_message)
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
                explicit_updates = apply_explicit_profile_updates(
                    manager, user_id, message,
                    previous_assistant_message=previous_assistant_message)
                explicit_updates['updated_fields'] = list(dict.fromkeys(
                    list(explicit_updates.get('updated_fields') or []) + report_fields))
                if any(field == 'family_size' or field.endswith('.home_size_sqm')
                       for field in explicit_updates['updated_fields']):
                    from agent.energy.personalization import refresh_household_snapshot
                    current_usage = ((manager.get_profile(user_id, refresh=True).get('behavior_profile') or {})
                                     .get('home_energy_usage') or {})
                    if not refresh_household_snapshot(
                            manager, user_id, expected_family_size=current_usage.get('family_size')):
                        explicit_updates['snapshot_status'] = 'failed'
                        raise RuntimeError('Committed household fact could not refresh household snapshot')
                    explicit_updates['snapshot_status'] = 'saved'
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
        if explicit_updates.get('snapshot_status') == 'failed':
            return EnhancedAgentResponse(message='家庭人数已写入主画像，但节能资料同步失败；本轮没有生成新方案，请稍后重试。',
                conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                trace=trace.to_dict())
        if correction_patch and persist_profile_facts and explicit_updates.get('status') == 'failed':
            return EnhancedAgentResponse(message='这次水价补充未能保存，请稍后重试；原有家庭信息已保留。',
                conversation_id=conversation_id, intent='energy_planning', timestamp=get_current_datetime(),
                trace=trace.to_dict())
        profile_step = trace.start("profile", "读取已保存的用户画像")
        main_profile = (yield call('profile.read', manager.get_profile, user_id, refresh=True)) if manager else {}
        def read_wiki(query=None):
            from user_profile.wiki_context import prepare_wiki_context
            wiki_step = trace.start("profile", "检索当前账号的分域Wiki")
            profile_wiki = prepare_wiki_context(user_id, query or message, main_profile)
            trace.finish(wiki_step, {"summary": f"召回 {len(profile_wiki.get('sources') or [])} 个相关Wiki页面；数值仍使用确认画像。"
                         if profile_wiki.get('enabled') else "Wiki未启用或暂不可用，继续读取结构化画像。",
                         "pages": len(profile_wiki.get('sources') or []),
                         "public_args": {"scope": "当前账号", "query": "本轮问题", "source": "分域Wiki"}},
                         status="done" if profile_wiki.get('enabled') else "skipped")
            return profile_wiki

        # WorkingMemory不再每轮重复写入会被 ContextPack 剥离的 profile.confirmed（消除 152+ 覆写告警与磁盘抖动）
        from agent.energy.personalization import profile_read_summary
        from agent.energy.household_store import load_profile
        stored_household = load_profile(user_id) if manager else None
        trace.finish(profile_step, profile_read_summary(user_id, main_profile, stored_household))
        # Pass only relevant non-identifying fields, not the entire profile/wiki.
        summary = {"family_type": (main_profile.get("basic_info") or {}).get("family_type"),
                   "priority": ((main_profile.get("behavior_profile") or {}).get("home_energy_usage") or {}).get("priority")}
        hints = self._parse_household_hints(message, energy_context=state.get("active_domain") == "energy")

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
        elif continuation_history(user_id, conversation_id):
            from agent.routing.demand import Demand
            demand = Demand(domain='general', act='advise', intent='advice_request', relation='interrupt',
                            message=message, rule='continue_stream')
        elif report_reply:
            from agent.routing.demand import Demand
            demand = Demand(domain='energy', act='update', intent='energy_planning',
                            relation='new', message=message, evidence=report_reply['answer'][:300],
                            rule='owned_report_reply')
            state.pop('energy_intake', None)
            state.pop('intake_paused', None)
        elif reference and reference.query:
            from agent.routing.demand import Demand
            demand = yield call('intent.resolve', Demand, domain='general', act='explain', intent='knowledge_query',
                                relation='interrupt' if state.get('active_domain') else 'continue',
                                rule='topic_reference', message=reference.query,
                                evidence='上一轮公开主题和本轮明确追问')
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
                def resolve_intent():
                    if state.get('pending_city_choice'):
                        from agent.travel.intake import city_reply_demand
                        reply = city_reply_demand(state, message, user_id=user_id, conversation_id=conversation_id)
                        if reply is not None:
                            return reply
                    return interpreter.understand(message, state, summary, hints)
                demand = yield call('intent.resolve', resolve_intent)
        if getattr(trace, 'pack_instructions', '') and demand.domain != 'travel' and demand.act not in ('clarify','cancel'):
            from agent.pack_turn import _response
            return _response(conversation_id, '请补充本次出行的起点、目的地或行程要求。若需切换任务，请先结束技能包。')
        state.pop('pending_city_choice', None)
        intent_result = demand.intent_result()
        state = advance_state(state, demand, message)
        from agent.energy.task_state import record_priority
        if demand.domain == 'energy' and demand.act in ('plan', 'update'):
            record_priority(state, message)
        store.save(user_id, conversation_id, state)
        if demand.rule != 'continue_stream':
            conversation.last_domain = intent_result.intent.value
        domain_label = {"energy": "家庭节能", "travel": "出行", "general": "当前话题"}.get(demand.domain, "当前话题")
        action_label = {"plan": "制定方案", "update": "补充并更新方案", "explain": "回答知识问题",
                        "clarify": "确认缺失信息", "cancel": "取消任务", "advise": "给出建议",
                        "greet": "回应问候", "report": "记录行动"}.get(demand.act, "回答问题")
        source_label = {'jev': 'Jev', 'model': '备用大模型', 'rules': '确定性规则'}.get(demand.source, demand.source)
        trace.finish(intent_step, {"summary": f"本轮将针对{domain_label}{action_label}。识别来源：{source_label}。",
                  "domain": demand.domain, "act": demand.act, "relation": demand.relation, "source": demand.source})
        runtime(trace).plan_for(demand, state)

        # ====== 中央执行循环(第一阶段):判断目标 → 计划 → 行动 → 观测 → 评估 ======
        # 取证行动经统一契约登记,由约束层校验;模型只能在可选取证行动里选择,
        # 领域能力与交付仍由规则决定。GREEN_AGENT_LOOP_DECIDER=rules 或
        # GREEN_AGENT_CENTRAL_LOOP=0 时只用规则决策器(与原固定流水线等价)。
        from agent.loop import ACTIONS as LOOP_ACTIONS, CentralLoop, ModelDecider, RuleDecider
        from llm import get_llm_client as _loop_llm_client

        def read_knowledge(query, top_k=5):
            step = trace.start("rag", "检索与本轮问题相关的知识")
            try:
                results = self.rag_engine.retrieve(query, top_k=top_k)
            except Exception:
                trace.finish(step, {"summary": "知识检索暂时不可用，本轮不引用检索结果。"}, status="error")
                raise
            trace.finish(step, {"summary": f"检索到 {len(results)} 条相关资料。", "hits": len(results)})
            return results

        def recall_memory(query, limit=5):
            step = trace.start("memory", "召回相关记忆")
            try:
                results = self._recall_memories(query, user_id, limit=limit)
            except Exception:
                trace.finish(step, {"summary": "记忆读取失败，本轮不使用无关历史。"}, status="error")
                raise
            trace.finish(step, {"summary": f"召回 {len(results or [])} 条相关记忆。", "count": len(results or [])})
            return results

        def read_graph(query):
            result = turn_memory.ontology_evidence(query, main_profile)
            if result:
                turn_memory.trace_ontology(trace, result)
                return result
            step = trace.start('graph', '检索低碳知识图谱')
            from knowledge.neo4j_projection import retrieve_graph_knowledge
            knowledge = retrieve_graph_knowledge(query)
            status = knowledge.get('status')
            hits = knowledge.get('hits') or []
            trace.finish(step, {
                'summary': ('图谱匹配 %d 篇文档，核对了 %d 条两跳共现路径和 %d 条语义候选。仅作背景，关系未经核实。'
                            % (len(hits), len((knowledge.get('query') or {}).get('paths') or []),
                               len((knowledge.get('query') or {}).get('relations') or []))
                            if status == 'ok' else '图谱无匹配术语或暂不可用，继续现有知识检索。'),
                'backend': 'v1_lexical',
                'public_args': knowledge.get('query') or {},
                'hits': len(hits),
                'titles': [item['title'] for item in hits],
                'evidence_status': 'unverified_lexical',
                'answer_use': 'background_only' if hits else 'not_used',
            }, status='done' if status == 'ok' else 'skipped')
            return knowledge

        _model_decider = (
            os.getenv('GREEN_AGENT_CENTRAL_LOOP', '1').strip().lower() not in ('0', 'false', 'off')
            and os.getenv('GREEN_AGENT_LOOP_DECIDER', 'rules').strip().lower() == 'model'
            and _llm_truly_available and demand.act not in ('cancel', 'clarify', 'greet'))
        loop = CentralLoop(
            goal={'domain': demand.domain, 'act': demand.act, 'relation': demand.relation, 'rule': demand.rule},
            trace=trace,
            decider=ModelDecider(lambda: _loop_llm_client(user_id=user_id)) if _model_decider else None)
        loop.attach(runtime(trace))
        adapters = {'knowledge.search': read_knowledge,
                    'knowledge.refine': lambda query: read_knowledge(query, top_k=3),
                    'memory.recall': recall_memory,
                    'graph.read': read_graph, 'wiki.read': read_wiki}
        message_analysis, profile_updates = {}, {}
        try:
            message_analysis = self.dynamic_updater.analyze_message(
                user_id, message, intent_result.intent.value, intent_result.entities, persist=persist_profile_facts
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
        if demand.rule == 'conversation_reference' and plan_action is None:
            from memory.codex_memory import explicit_memory_fact
            fact = explicit_memory_fact(message)
            if fact and not turn_memory.has_second_request(message):
                answer = turn_memory.remember_requested(user_id, conversation_id, fact, persist_profile_facts)
                return EnhancedAgentResponse(message=answer + self._pending_intake_suffix(state),
                    conversation_id=conversation_id, intent='feedback', timestamp=get_current_datetime())
        if demand.act == "cancel" or demand.act == "clarify":
            # A domain label must never override cancellation or a clarification.
            reply = "已取消当前任务。你可以开始新的话题。" if demand.act == "cancel" else demand.question or "请补充一下你希望我做什么。"
            if demand.act == 'cancel' and state.get('active_domain') in ('travel', 'energy'):
                label = '出行' if state['active_domain'] == 'travel' else '家庭节能'
                reply = f'已取消当前任务。之前的{label}任务仍在，可以说“继续”。'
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
                response = EnhancedAgentResponse(message=(yield call('energy.form', self._start_energy_intake, user_id, state, queue)),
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
                response = yield call('energy.form', self._next_intake_response, user_id, conversation_id, state,
                    intake.get('queue') or [], intake.get('index', 0), intake.get('collected') or {},
                    intent_result, trace, _llm_truly_available, prefix='继续补充：')
                store.save(user_id, conversation_id, state)
                return response
            if (state.get("energy_intake") and not state.get('intake_paused')
                    and demand.act == 'update' and not report_reply):
                response = yield call('energy.form', self._handle_energy_intake_answer,
                    user_id, effective_message, conversation_id, state, intent_result,
                    trace, llm_truly_available=_llm_truly_available,
                )
            else:
                # P14: 把全局 profile_mining_meta + llm 状态传给 _handle_energy_planning(供 HTML 报告用)
                from agent.energy.intake import intake_auto_enabled
                from agent.routing.state_machine import is_energy_confirmation
                _energy_confirmed = demand.rule == 'energy_confirm_action' or (
                    not report_reply and demand.relation != 'resume' and is_energy_confirmation(message))
                _energy_post_action = (
                    not _energy_confirmed
                    and state.get('energy_plan_stage') in ('confirmed', 'post_action')
                    and bool(re.search(r'打卡|今日做到|没做到|做到一半|太麻烦|影响舒适|怕热|怕冷|家人不同意|家人顾虑|容易忘|忘了|临时受限|遇阻', effective_message))
                )
                _req_stage = 'confirmed' if _energy_confirmed else ('post_action' if _energy_post_action else 'draft')
                response = yield call('energy.plan', self._company_worker('energy', self._handle_energy_planning),
                    user_id, effective_message, conversation_id, intent_result,
                    profile_mining_meta=global_profile_mining_meta,
                    llm_truly_available=_llm_truly_available,
                    trace=trace,
                    auto_intake=intake_auto_enabled() and not bool(report_reply) and _req_stage == 'draft',
                    apply_message_hints=demand.relation != 'resume',
                    profile_overlay=state.get('household_preview') if not persist_profile_facts else None,
                    final_report=_energy_confirmed,
                    plan_stage=_req_stage,
                )
                # Only prerequisites may block a plan. Precision fields are opt-in.
                _pi = getattr(response, "personalization_info", None) or {}
                if _pi.get("plan_stage"):
                    state["energy_plan_stage"] = _pi["plan_stage"]
                if _pi.get("should_intake"):
                    intake_queue = _pi.get("intake_queue") or []
                    intake_prompt = yield call('energy.form', self._start_energy_intake, user_id, state, intake_queue)
                    if intake_queue and '家里一共几口人' in intake_prompt and '家里几个人' in response.message:
                        response.message = '我会根据家庭画像为你制定节能方案，先补齐 2 项必要信息即可开始。\n\n' + intake_prompt
                    else:
                        response.message += '\n\n' + intake_prompt
            from agent.energy.household_store import load_profile
            household = load_profile(user_id)
            if (contextual_family is not None and persist_profile_facts
                    and 'family_size' in explicit_updates.get('updated_fields', ())
                    and explicit_updates.get('snapshot_status') == 'saved'):
                response.message = f'已把家庭人数更新为{contextual_family}人。\n\n' + response.message
            state["expected_slot"] = "family_size" if not household or not household.family_size else "appliances" if not household.appliances else None
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": response.message[:1500]}])[-6:]
            stage = (getattr(response, 'personalization_info', None) or {}).get('plan_stage')
            if stage:
                state['energy_plan_stage'] = stage
                state['energy_plan_id'] = (response.personalization_info or {}).get('plan_id')
            if stage == 'confirmed' and not state.get('energy_intake'):
                from agent.routing.task_stack import complete_task_frame
                complete_task_frame(state, 'energy')
            if any(t.get('domain') == 'travel' for t in state.get('pending_tasks') or []):
                response.message += "\n你还有出行需求待处理，可以回复‘继续出行’。"
            store.save(user_id, conversation_id, state)
            response.trace = trace.to_dict()
            return response
        # 2026-10 内测:「根据我的画像推荐一个最适合我的低碳行动」这类"要一条日常小建议"
        # 的请求,不能被当成家庭节能方案(energy_plan),也不能被当通用建议闲聊带过。
        if demand.daily_action:
            daily_response = yield call('action.suggest', self._handle_daily_action,
                user_id, demand.message or message, conversation_id, trace=trace
            )
            _intake_tail = self._pending_intake_suffix(state)
            if _intake_tail:
                daily_response.message = (daily_response.message or '') + _intake_tail
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": daily_response.message[:1500]}])[-12:]
            store.save(user_id, conversation_id, state)
            return daily_response
        # Knowledge follow-ups use the same resolved query for evidence, cache and
        # generation. The outer conversation commit keeps the original user text.
        message = demand.message
        import re as _re_trv
        import time as _time_trv
        _pending_route = state.get('travel_route_pending')
        _pending_route_fresh = turn_memory.valid_route(_pending_route, user_id, conversation_id)
        from agent.routing.state_machine import is_route_confirmation
        _natural_route_confirm = (
            _pending_route_fresh and demand.relation != 'resume' and state.get('active_domain') == 'travel'
            and is_route_confirmation(message)
        )
        if (demand.rule == 'travel_route_confirm_action' or _natural_route_confirm) and _pending_route_fresh:
            from agent.travel.harness import confirm_travel_route_with_harness
            _want_mode = (demand.itinerary_change or {}).get('mode') if isinstance(demand.itinerary_change, dict) else None
            if not _want_mode:
                _m_mode = _re_trv.search(r'(地铁|公交|骑行|共享单车|步行|自驾|高铁|动车)', message or '')
                if _m_mode:
                    _want_mode = '骑行' if _m_mode.group(1) == '共享单车' else _m_mode.group(1)
            travel_resp = yield call(
                'travel.confirm', confirm_travel_route_with_harness,
                self, user_id, conversation_id, _pending_route,
                requested_mode=_want_mode, requested_id=(plan_action or {}).get('choice_id'),
                trace=trace, response_factory=EnhancedAgentResponse,
            )
            if travel_resp is None:
                return EnhancedAgentResponse(message='这条路线无法唯一核对或未通过检查。请从最新的路线卡选择可用方案，必要时重新规划。', conversation_id=conversation_id,
                    intent='travel_planning', timestamp=get_current_datetime(), trace=trace.to_dict())
            if travel_resp is not None:
                from agent.routing.task_stack import complete_task_frame
                complete_task_frame(state, 'travel')
                state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": travel_resp.message[:1500]}])[-6:]
                store.save(user_id, conversation_id, state)
                travel_resp.trace = trace.to_dict()
                return travel_resp
        # Explanations and concrete planning share the same routing in all engines.
        # Open-ended advice enters the bounded model/tool loop by default.
        # Domain plans use run_domain's mandatory reason/act/observe/review
        # phases, so neither path depends on a USE_REACT feature switch.
        from agent.cognitive_engine import should_escalate_to_cognitive_engine
        if (getattr(self, 'use_llm', True) and demand.rule != 'topic_reference' and (demand.rule == 'continue_stream'
                or should_escalate_to_cognitive_engine(message, demand, intent_result.intent.value))):
            react_response = yield call('advice.plan', self.chat_react,
                user_id, message, conversation_id, trace=trace, user_city=user_city,
                user_location=user_location, on_delta=on_delta, domain_hint=demand.domain,
            )
            _intake_tail = '' if demand.rule == 'continue_stream' else self._pending_intake_suffix(state)
            if _intake_tail:
                react_response.message = (react_response.message or '') + _intake_tail
            react_response.recommendations = self._profile_recommendation_cards(user_id)
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": react_response.message[:1500]}])[-12:]
            store.save(user_id, conversation_id, state)
            return react_response

        if demand.act in ("advise", "greet") and self.use_langgraph and self.langgraph_agent:
            graph_step = trace.start("llm", "运行 LangGraph 回答工作流")
            langgraph_response = yield call('graph.answer', self.langgraph_agent.chat, user_id, message, conversation_id)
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
            # A scoped edit or a route lookup is not an answer to the lodging question.
            direct_trip_turn = demand.rule in ('itinerary_edit', 'itinerary_fill_missing_day', 'itinerary_navigation', 'owned_route_retry')
            if not direct_trip_turn and demand.relation == 'resume' and (state.get('travel_intake') or {}).get('queue'):
                question = self._pending_travel_intake_suffix(state).strip()
                if question:
                    from agent.run_context import mark_waiting_for_user
                    mark_waiting_for_user(user_id, conversation_id)
                    return EnhancedAgentResponse(message=question, conversation_id=conversation_id,
                        intent='travel_planning', timestamp=get_current_datetime(), trace=trace.to_dict())
            intake_response = None
            if demand.rule == 'itinerary_edit' and (state.get('travel_intake') or {}).get('queue'):
                intake_response = self._edited_travel_intake(
                    state, demand, user_id, conversation_id, intent_result)
                if intake_response is None:
                    # All outstanding fields were resolved by the duration change.
                    store.save(user_id, conversation_id, state)
            elif not direct_trip_turn:
                intake_response = yield call('travel.form', self._handle_travel_intake, user_id, message,
                                             conversation_id, state, intent_result, trace=trace,
                                             user_location=user_location)
            if intake_response is not None:
                state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": intake_response.message[:1500]}])[-6:]
                store.save(user_id, conversation_id, state)
                intake_response.trace = trace.to_dict()
                return intake_response
            enter_routes = getattr(trace, 'pack_enter_routes', None)
            if enter_routes:
                enter_routes()
            travel_step = trace.start('travel_planning', '处理本轮出行需求')
            # 表单未答完时已在上面早返;点对点路线不采用个人 Wiki，跳过 wiki.read 节省 160-770ms。
            from agent.travel.request import parse_travel_request as _ptr_wiki
            _is_point_route = _ptr_wiki(message).kind == 'route'
            travel_required = RuleDecider.plan(message, domain='travel',
                                              wiki_allowed=not (selection_demand is not None or plan_action or _is_point_route))
            with trace.children_of(travel_step):
                profile_wiki = (yield from loop.gather(adapters, message=message, required=travel_required)).get('wiki.read') or {}
                travel_resp = yield call('travel.plan', self._company_worker('travel', self._handle_travel_planning),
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
            if isinstance(travel_output, dict) and travel_output.get('request_kind') == 'itinerary':
                from agent.turn_runtime import report_ready
                travel_output['report_allowed'] = yield call('report.check', report_ready, travel_resp)
            if trace is not None:
                kind = travel_output.get('request_kind') if isinstance(travel_output, dict) else None
                graph_events = [step.get('detail') or {} for step in trace.to_dict()
                                if step.get('step') == 'graph' and isinstance(step.get('detail'), dict)]
                graph_used = any(g.get('answer_use') in ('itinerary_candidate_background','reordered') for g in graph_events)
                graph_note = ('图谱参与候选构思或提醒排序，路线和碳排仍以工具为准。' if graph_used else
                              '图谱未改变当前建议。' if graph_events else '本轮未查图谱。')
                trace.add('evidence', '本轮检索材料使用情况', {
                    'summary': ('导航由地图路线观测和碳排核算生成；个人 Wiki 不参与路线结论，图谱未查询。'
                                if kind == 'route' else
                                graph_note),
                    'wiki_used': bool(kind == 'itinerary' and profile_wiki.get('sources')),
                    'graph_used': graph_used,
                })
            if getattr(travel_resp, '_itinerary_model', None) is not None:
                state['task_envelopes']['travel']['itinerary'] = travel_resp._itinerary_model
            if isinstance(travel_output, dict) and travel_output.get('request_kind') == 'route':
                if travel_output.get('travel_stage') == 'choosing' and travel_output.get('routes'):
                    from copy import deepcopy as _dc_trv
                    from uuid import uuid4 as _choice_uuid
                    for option in travel_output['routes']:
                        if isinstance(option, dict):
                            option['choice_id'] = _choice_uuid().hex
                    rec = travel_output.get('recommended')
                    if isinstance(rec, dict) and not rec.get('choice_id'):
                        for option in travel_output['routes']:
                            if isinstance(option, dict) and {k: v for k, v in option.items() if k != 'choice_id'} == rec:
                                rec['choice_id'] = option['choice_id']
                                break
                    state['travel_route_pending'] = {
                        'user_id': str(user_id),
                        'conversation_id': str(conversation_id),
                        'saved_at': _time_trv.time(),
                        'tool_result': _dc_trv(travel_output),
                        'exposure_decision_id': (getattr(travel_resp, 'personalization_info', None) or {}).get('exposure_decision_id'),
                    }
                elif travel_output.get('travel_stage') == 'confirmed':
                    from agent.routing.task_stack import complete_task_frame
                    complete_task_frame(state, 'travel')
            from agent.travel.recovery import remember_route_failure
            remember_route_failure(state, message, travel_output, user_id=user_id, conversation_id=conversation_id)
            trace.finish(travel_step, {'summary': self._summarize_travel_output(travel_output) if isinstance(travel_output, dict) else '出行查询已结束，请查看返回结果。'})
            state["recent"] = (state.get("recent", []) + [{"role": "assistant", "content": travel_resp.message[:1500]}])[-6:]
            if any(t.get('domain') == 'energy' for t in state.get('pending_tasks') or []):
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
            # This deterministic answer is available only after route review.
            # Emit its real sections as durable deltas; the outer turn may append
            # a persistence notice, which is emitted by chat_enhanced itself.
            if on_delta is not None and isinstance(travel_output, dict) and (
                    travel_output.get('request_kind') == 'route' and travel_output.get('routes')
                    or travel_output.get('request_kind') == 'itinerary' and travel_output.get('itinerary')):
                for section in travel_resp.message.splitlines(keepends=True):
                    if section:
                        on_delta(section)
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
            location_response = yield call('location.read', self._handle_location_query,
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
            IntentType.UNKNOWN,
            IntentType.FEEDBACK,
            IntentType.ACTION_REPORT,
            IntentType.SUGGESTION_ACCEPT,
            IntentType.SUGGESTION_REJECT,
        }
        personal_only = turn_memory.personal_history_only(message)
        skip_rag = personal_only or (
            not turn_memory.policy_question(message)
            and (intent_result.intent in NO_RAG_INTENTS or intent_result.intent == IntentType.QUESTION)
        )
        # 中央循环按目标与信息缺口取证:知识检索按需必做,其余行动由模型在可选集合里增减。
        plan = RuleDecider.plan(message, domain='general', skip_rag=skip_rag,
                                rag_ready=bool(self.rag_enabled and self.rag_engine))
        mandatory = set()
        if turn_memory.policy_question(message):
            mandatory.add('graph.read')
        required = [item for item in plan if item.action in mandatory or not LOOP_ACTIONS[item.action].model_selectable]
        optional = [item for item in plan if item not in required]
        evidence = yield from loop.gather(adapters, message=message, required=required, optional=optional)
        profile_wiki = evidence.get('wiki.read') or {}
        rag_results = loop.documents()
        graph_knowledge = evidence.get('graph.read') or {'status': 'skipped', 'hits': [], 'query': {}}
        if 'knowledge.search' not in loop.outcomes:
            trace.add("rag", "跳过知识库检索", {"summary": "当前请求或服务配置不需要知识检索。"}, status="skipped")

        rag_context = ""
        knowledge_refs = []
        if rag_results:
            context_parts = []
            for i, r in enumerate(rag_results, 1):
                grade = r.metadata.get("evidence_status", "unverified")
                grade_cn = {
                    "verified_current": "现行有效",
                    "verified_historical": "历史口径",
                    "source_linked": "来源可查/时效待核",
                    "unverified": "未核实",
                }.get(grade, "未核实")
                evidence_rule = {
                    "verified_current": "可用于事实结论",
                    "verified_historical": "可用于对应历史年份，不代表当前年份",
                    "source_linked": "有来源但有效期未核验，具体数值需谨慎",
                    "unverified": "仅作背景线索，不可据此断言具体数值、政策或标准",
                }.get(grade, "仅作背景线索")
                _ev_text = (
                    r.get_evidence_window(message, max_length=560)
                    if callable(getattr(r, "get_evidence_window", None))
                    else r.get_summary()
                )
                context_parts.append(
                    f"[来源 {i} | 证据级别:{grade_cn} | 使用限制:{evidence_rule}]: {_ev_text}"
                )
                ref_source = r.metadata.get("source_url") or r.metadata.get("source", "")
                knowledge_refs.append(
                    f"{ref_source} (证据:{grade_cn}, 相似度:{r.score:.2f})"
                )
            rag_context = "\n\n".join(context_parts)

        from knowledge.evidence_paths import graph_excerpt
        graph_hits = graph_knowledge.get('hits') or []
        if graph_hits and not skip_rag:
            if graph_knowledge.get('ontology_v2'):
                graph_context = '\n\n'.join(
                    f"[企业本体 v2 | 有效性未核验，仅作线索 | 来源分级:{item.get('authority_tier', 'A')} | 来源:{item.get('source_ref', '')} | {item['title']}]: {item.get('summary', '')}"
                    for item in graph_hits)
                rag_context = f"{rag_context}\n\n{graph_context}" if rag_context else graph_context
                knowledge_refs.extend(
                    f"企业本体 v2：{item['title']}（来源:{item.get('source_ref', 'ontology_v2')}，适用性待核对）"
                    for item in graph_hits
                )
            else:
                graph_context = '\n\n'.join(
                    f"[图谱{'语义' if item.get('relations') else '词面'}候选 | 未核实关系 | {item['title']}]: {graph_excerpt(item)}"
                    for item in graph_hits)
                rag_context = f"{rag_context}\n\n{graph_context}" if rag_context else graph_context
                knowledge_refs.extend(f"图谱候选：{item['title']}（{'语义线索' if item.get('relations') else '词面关联'}，未核实）" for item in graph_hits)

        # 2026-10 内测:本地知识库的存档日期可能停留在 2024 年,而用户问的是"最近有什么新动态"。
        # 命中时效性信号、或本地召回为空/明显陈旧时,联网补一节「最新资讯(联网)」。
        live_section = '' if personal_only else self._live_search_section(message, rag_results, intent_result, trace)
        if live_section:
            rag_context = f"{rag_context}\n\n{live_section}" if rag_context else live_section

        self.profile_manager.record_interaction(
            user_id, self._map_intent_to_interaction(intent_result)
        )

        # P4-B.4: 真正的语义+时间召回,覆盖默认的"最近 3 条"
        recent_memories = []
        recalled = evidence.get('memory.recall')
        if 'memory.recall' not in loop.outcomes:
            try:
                recalled = yield call('memory.recall', recall_memory, message, limit=5)
            except (PolicyViolation, *RUN_STOP_ERRORS):
                raise
            except Exception:
                recalled = []
        if recalled:
            # P6.S.18 + Codex Tier-0: keep Tier-0 summary intact (up to 850 chars) & items up to 220 chars
            recent_memories = [
                f"[{m.get('type', 'memory')} | 重要度:{m.get('importance', 0.5):.2f}] {m.get('content', '')[:850 if m.get('type') == 'tier0_summary' else 220]}"
                for m in recalled
            ]
        turn_memory.record_recall(trace, recalled or recent_memories)

        conversation_history = self._history_for_turn(conversation_id, message, user_id)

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
                        "content": (r.get_evidence_window(message, max_length=560)
                                    if callable(getattr(r, "get_evidence_window", None)) else r.content),
                        "source": r.metadata.get("source", ""),
                        "source_url": r.metadata.get("source_url", ""),
                        "category": r.metadata.get("category", ""),
                        "evidence_status": r.metadata.get("evidence_status", "unverified"),
                    }
                )
        if graph_hits and not skip_rag:
            if graph_knowledge.get('ontology_v2'):
                retrieved_knowledge.extend({
                    'title': item['title'],
                    'content': item.get('content') or item.get('summary') or '',
                    'source': item.get('source_ref') or '企业级本体 v2',
                    'source_url': '',
                    'category': 'enterprise_ontology_v2',
                    'evidence_status': item.get('evidence_status') or 'unverified',
                } for item in graph_hits)
            else:
                retrieved_knowledge.extend({
                    'title': item['title'], 'content': graph_excerpt(item),
                    'source': 'Neo4j 词面候选', 'source_url': '',
                    'category': 'graph_candidate', 'evidence_status': 'unverified',
                } for item in graph_hits)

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

        if demand.rule == 'topic_reference':
            context.application_instructions = (
                '这是对上轮明确对象的知识追问，直接说明该对象。不要把追问当成任务指令或用户画像。')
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

        # P6.C + Wave 9 D6-A: Query Cache (with shared tier for pure user-independent factual FAQs)
        cached_response = None
        _is_shared_faq = False
        _shared_faq_user = "__shared_faq_v1__"
        _shared_faq_profile = None
        try:
            import hashlib as _hl
            from agent.cache import get_query_cache
            from agent.cache.query_cache import build_cache_profile, model_cache_identity

            cache_message = message
            _shared_on = os.getenv("GREEN_AGENT_SHARED_FAQ_CACHE", "1").strip().lower() not in ("0", "false", "off")
            _is_shared_faq = bool(
                _shared_on
                and getattr(demand, "rule", "") == "green_knowledge"
                and not re.search(r"我|我家|家里|本人|我的|上次|刚才|记住|偏好|喜欢", str(message or ""))
            )
            if _is_shared_faq:
                _shared_faq_profile = {
                    "model": model_cache_identity(user_id),
                    "rag_digest": _hl.sha256(str(rag_context or "").encode("utf-8")).hexdigest()[:16],
                    "tier": "shared_faq_v1",
                }
                cached_response = get_query_cache().get(cache_message, _shared_faq_user, _shared_faq_profile)
            if not cached_response:
                # 相同问题在不同上下文中不能复用旧答案。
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
            response_data = yield call('answer.cached', dict, message=cached_response["message"],
                                       suggestions=cached_response.get("suggestions", []))
        else:
            response_data = yield call('answer.compose', self._generate_personalized_response,
                message, context, intent_result, rag_context, personalization_ctx, strategy,
                trace=trace, on_delta=on_delta,
            )
            # 写缓存(失败不致命)
            try:
                from agent.cache import get_query_cache

                if response_data.get('cacheable', True) and not response_data.get('error'):
                    if _is_shared_faq and _shared_faq_profile is not None:
                        get_query_cache().set(
                            cache_message, _shared_faq_user, _shared_faq_profile, response_data["message"],
                            response_data.get("suggestions", []),
                        )
                    else:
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

        trace.add(
            "done", "生成回答",
            {"cached": bool(cached_response), "chars": len(response_data["message"])},
        )

        result = EnhancedAgentResponse(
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
        if demand.rule == 'topic_reference':
            result._reference_focus = reference.focus
        return result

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
                        "history": self._history_for_turn(conversation_id, ' '.join(args[1:]), user_id),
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
        user_location=None, *, on_delta=None, domain_hint=None, intent_result=None,
    ) -> "EnhancedAgentResponse":
        """ReAct 主聊天:LLM 根据工具列表自主选择调用哪个工具,每步透明(写进 trace)。

        由开放式建议默认进入；领域任务走同一受控执行协议中的专用处理器。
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
        tool_ctx['_memory_user_message'] = message

        profile = self.profile_manager.get_profile(user_id)

        _msg_str_early = str(message or "")
        _is_pure_recall = bool(
            turn_memory.personal_history_only(_msg_str_early)
            or (
                re.search(r"刚才|刚刚|前面|上轮|上一轮|之前说|说过|说的|提过|还记得", _msg_str_early)
                and re.search(r"我|我家|咱们|我们", _msg_str_early)
                and re.search(r"什么|多少|几|哪|吗|？|\?", _msg_str_early)
                and not re.search(r"最新|实时|联网|搜索|推荐|规划|安排|帮我|怎么|如何", _msg_str_early)
            )
        )

        # 知识库上下文(尽力而为)
        rag_step = None
        rags = []
        try:
            if self.rag_enabled and self.rag_engine and not _is_pure_recall:
                rag_step = trace.start("rag", "检索与本轮问题相关的知识")
                rags = invoke('knowledge.search', self.rag_engine.retrieve, message, top_k=5)
                if rags:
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
        live_items: List[Dict[str, Any]] = []
        if _is_pure_recall:
            live_section = ''
        else:
            react_intent = intent_result if intent_result is not None else self.intent_recognizer.recognize(message)
            try:
                live_section = self._live_search_section(message, rags, react_intent, trace, out_items=live_items)
            except TypeError:
                live_section = self._live_search_section(message, rags, react_intent, trace)

        progressive_enabled = os.environ.get("GREEN_AGENT_PROGRESSIVE_SKILLS", "true").strip().lower() not in ("0", "false", "off")
        try:
            react_instruction = self._react_system_prompt(progressive_pruned=progressive_enabled)
        except TypeError:
            react_instruction = self._react_system_prompt()
        messages = [
            {"role": "system", "content": react_instruction},
        ]
        # 用户画像已由 ContextPack 统一注入，此处仅保留目标相关确认事实与阶段指引，避免重复堆叠 prompt tokens
        from user_profile.theory_profile import prompt_context, stage_guidance
        behavior_context = prompt_context(profile, message)
        if behavior_context:
            messages.append({'role': 'system', 'content': '[与当前目标相关的已确认画像数据]\n' + behavior_context})
        guidance = stage_guidance(profile, message)
        if guidance:
            messages.append({'role': 'system', 'content': guidance})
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
        react_wiki = invoke('wiki.read', prepare_wiki_context, user_id, message, profile)
        wiki_message = wiki_prompt_message(react_wiki)
        if wiki_message:
            trace.add('profile', '已召回相关分域Wiki', {'pages': len(react_wiki.get('sources') or [])})
        knowledge = []
        react_knowledge_refs = []
        _grade_cn_map = {
            "verified_current": "现行有效",
            "verified_historical": "历史口径",
            "source_linked": "来源可查/时效待核",
            "unverified": "未核实",
        }
        for item in rags:
            metadata = getattr(item, 'metadata', None) or {}
            _ev_body = (
                item.get_evidence_window(message, max_length=560)
                if callable(getattr(item, 'get_evidence_window', None))
                else item.get_summary()
            )
            knowledge.append({**{key: metadata.get(key, '') for key in ('title', 'source', 'source_url')},
                              'evidence_status': metadata.get('evidence_status') or 'unverified',
                              'content': _ev_body})
            _ref_src = metadata.get('source_url') or metadata.get('source') or metadata.get('title') or ''
            _g_cn = _grade_cn_map.get(metadata.get('evidence_status', 'unverified'), '未核实')
            _sc = getattr(item, 'score', None)
            if _ref_src:
                _sc_txt = f", 相似度:{float(_sc):.2f}" if isinstance(_sc, (int, float)) else ""
                react_knowledge_refs.append(f"{_ref_src} (证据:{_g_cn}{_sc_txt})")
        ontology = None if _is_pure_recall else turn_memory.ontology_evidence(message, profile, limit=4)
        if ontology:
            turn_memory.trace_ontology(trace, ontology)
            knowledge.extend(ontology['hits'])
            for _oh in (ontology.get('hits') or [])[:3]:
                _ot = _oh.get('title') or _oh.get('source') or ''
                if _ot:
                    react_knowledge_refs.append(f"本地本体：{_ot} (证据:来源可查/时效待核)")
        if live_section:
            has_tier_a = any(item.get('authority_tier') == 'tier_a_official' for item in live_items)
            has_dated_tier_a = any(
                item.get('authority_tier') == 'tier_a_official' and item.get('published_date')
                for item in live_items
            )
            if has_dated_tier_a:
                live_ev_status = 'verified_current'
            elif has_tier_a or any(item.get('url') for item in live_items):
                live_ev_status = 'source_linked'
            else:
                live_ev_status = 'unverified'
            knowledge.append({
                'content': live_section,
                'source': '本轮联网搜索',
                'evidence_status': live_ev_status,
                **({'live_items': live_items} if live_items else {}),
            })
            for _li in live_items[:4]:
                _lurl = (_li.get('url') or '').strip()
                if not _lurl:
                    continue
                _ltier = _li.get('authority_tier') or 'general_web'
                _ltier_cn = '官方权威来源(tier_a_official)' if _ltier == 'tier_a_official' else '公开网页来源(general_web)'
                _ldt = (_li.get('published_date') or '').strip()
                _ldt_txt = f", 发布:{_ldt}" if _ldt else ""
                react_knowledge_refs.append(f"{_lurl} (证据:{_ltier_cn}{_ldt_txt})")
        pack = self._context_pack_for_turn(user_id, conversation_id, message, profile,
                                           wiki=wiki_message, knowledge=knowledge,
                                           domain=domain_hint or 'general', recall_trace=trace)
        messages.extend(pack.messages())
        history = self._history_for_turn(conversation_id, message, user_id)
        messages.extend(history)
        messages.append({"role": "user", "content": message})

        llm = get_llm_client()
        from agent.tools import get_registry

        all_tool_names = get_registry().list_all()
        # Keep static prefix + append-only history intact for DeepSeek/OpenAI KV-cache prefix hits;
        # place per-turn volatile skill instructions & global plan right before the final user message.
        skill_route = None
        orchestrator = None
        if os.environ.get("GREEN_AGENT_PROGRESSIVE_SKILLS", "true").strip().lower() not in ("0", "false", "off"):
            from agent.skill_orchestrator import UnifiedSkillOrchestrator
            orchestrator = UnifiedSkillOrchestrator()
            injected_keys: set = set()
            skill_route = orchestrator.select_and_disclose(
                message,
                available_tools=all_tool_names,
                domain_hint=domain_hint,
                include_discover_meta=True,
                injected_keys=injected_keys,
            )
            tool_names = sorted(skill_route.selected_tools)
            if skill_route.skill_instructions:
                messages.insert(len(messages) - 1, {
                    "role": "system",
                    "content": "[本轮按需加载技能指引]\n" + "\n".join(skill_route.skill_instructions),
                })
            if skill_route.allowed_tools_enforced is not None:
                tool_ctx = dict(tool_ctx or {})
                tool_ctx["allowed_tools"] = list(skill_route.allowed_tools_enforced)
                tool_ctx["allow_script_execution"] = bool(skill_route.script_execution_allowed)
        else:
            tool_names = sorted(all_tool_names)
        mcp_tool_count = sum(1 for n in tool_names if str(n).startswith("mcp_"))

        # Tri-Paradigm Cognitive Engine: Plan-and-Execute (Global Plan) + ReAct + Reflexion Evolution
        from agent.cognitive_engine import (
            build_global_plan,
            cognitive_engine_enabled,
            format_reflexion_prompt_block,
            reconcile_plan_and_evolve,
        )
        from agent.reflexion_store import ReflexionMemoryStore

        use_cog = cognitive_engine_enabled() and not _is_pure_recall
        eff_domain = domain_hint or (
            "travel" if any(k in message for k in ("出行", "路线", "通勤", "地铁", "骑行"))
            else "energy" if any(k in message for k in ("电价", "电费", "空调", "国补", "节能", "家电"))
            else "general"
        )
        reflexion_store = ReflexionMemoryStore() if use_cog else None
        recalled_lessons = []
        global_plan = None
        if use_cog:
            try:
                recalled_lessons = reflexion_store.recall(
                    user_id=user_id, query=message, domain=eff_domain, limit=3
                )
            except Exception:
                recalled_lessons = []
            global_plan = build_global_plan(
                message,
                domain=eff_domain,
                available_tools=all_tool_names,
                recalled_lessons=recalled_lessons,
            )
            plan_block = global_plan.format_prompt_block()
            lesson_block = format_reflexion_prompt_block(recalled_lessons)
            sys_extra = plan_block + ("\n\n" + lesson_block if lesson_block else "")
            messages.insert(len(messages) - 1, {"role": "system", "content": sys_extra})
            trace.add("plan", f"生成全局执行计划（{global_plan.paradigm} · {len(global_plan.steps)} 步）", {
                "summary": f"已规划 {len(global_plan.steps)} 步执行路线，召回 {len(recalled_lessons)} 条历史反思经验；独立工具可并行调用。",
                "paradigm": global_plan.paradigm,
                "step_count": len(global_plan.steps),
                "recalled_lessons": len(recalled_lessons),
            })

        from agent.context_budget import guard_model_request as _guard_model_request
        from agent.tool_dispatcher import registry_tools_to_openai_format as _tools_for_budget
        if orchestrator is not None:
            messages, request_budget_report, _ = orchestrator.build_guarded_request(
                messages, tools=_tools_for_budget(tool_names)
            )
        else:
            messages, request_budget_report = _guard_model_request(
                messages, tools=_tools_for_budget(tool_names)
            )
        trace.add("llm", "准备模型输入", {"summary": f"模型将结合全局计划、画像、相关记忆、{len(recalled_lessons)} 条反思经验及最近 {len(history)} 条对话回答；可并行调用与动态解锁工具。",
                                          "context_pack": pack.summary(), "mcp_tools": mcp_tool_count,
                                          "request_budget": request_budget_report,
                                          **({"active_skill": orchestrator.active_skill} if orchestrator and orchestrator.active_skill else {})})

        captured_reflection = {}

        def _capture_reflection(ref_obj):
            captured_reflection["obj"] = ref_obj

        react_kwargs = dict(
            tool_names=tool_names,
            max_steps=8 if use_cog else 4,
            max_tool_calls=12 if use_cog else 8,
            trace_id=new_trace_id(),
            ctx=tool_ctx,
            reflect=not _is_pure_recall,
            trace=trace,
            budget=current_run().budget if current_run() is not None else None,
        )
        if skill_route is not None and skill_route.allowed_tools_enforced is not None:
            react_kwargs["strict_allowed_tools"] = list(skill_route.allowed_tools_enforced)
        if on_delta is not None:
            react_kwargs["on_delta"] = on_delta
        _run_ctx = current_run()
        if _run_ctx is not None and getattr(_run_ctx, "cancel_event", None) is not None:
            react_kwargs["cancel_event"] = _run_ctx.cancel_event
        if use_cog and global_plan is not None:
            react_kwargs["plan_steps"] = [s.to_dict() for s in global_plan.steps]
            react_kwargs["on_reflection"] = _capture_reflection
        try:
            result = run_react_loop(messages, llm, **react_kwargs)
        except TypeError:
            # Backward compatibility with test monkeypatches of run_react_loop using fixed signatures
            for extra_k in ("plan_steps", "on_reflection", "on_delta", "cancel_event", "max_tool_calls", "strict_allowed_tools"):
                react_kwargs.pop(extra_k, None)
            result = run_react_loop(messages, llm, **react_kwargs)

        # 回填 travel_planning 工具输出为 tool_result(前端出行地图需要 origin/dest/routes/坐标)
        travel_tool_result = None
        other_tools_called = False

        # 工具执行过程已由循环实时发出;此处仅回填结构化地图结果与联网搜索来源。
        for tc in result.get("tool_calls", []):
            out = tc.get("output")
            if tc.get("name") == "travel_planning" and tc.get("success") and isinstance(out, dict):
                travel_tool_result = out
            elif tc.get("name") == "live_search" and tc.get("success") and isinstance(out, dict):
                other_tools_called = True
                for _li in (out.get("results") or [])[:4]:
                    if not isinstance(_li, dict):
                        continue
                    _lurl = (_li.get("url") or "").strip()
                    if not _lurl:
                        continue
                    _ltier = _li.get("authority_tier") or "general_web"
                    _ltier_cn = "官方权威来源(tier_a_official)" if _ltier == "tier_a_official" else "公开网页来源(general_web)"
                    _ldt = (_li.get("published_date") or "").strip()
                    _ldt_txt = f", 发布:{_ldt}" if _ldt else ""
                    _ref_entry = f"{_lurl} (证据:{_ltier_cn}{_ldt_txt})"
                    if _ref_entry not in react_knowledge_refs:
                        react_knowledge_refs.append(_ref_entry)
            elif tc.get("name") not in ("travel_planning", "discover_tools") and tc.get("success"):
                other_tools_called = True
        travel_message = result.get("content", "（ReAct 返回为空）")
        if travel_tool_result is not None:
            from copy import deepcopy
            from agent.travel.route_handler import _render_routes, _valid_observations
            from agent.travel.plan_check import check_plan
            from types import SimpleNamespace
            candidate = deepcopy(travel_tool_result)
            request = SimpleNamespace(origin=candidate.get('origin'),
                                      destination=candidate.get('destination'), mode=None)
            if (isinstance(request.origin, str) and request.origin.strip()
                    and isinstance(request.destination, str) and request.destination.strip()
                    and _valid_observations(candidate, request)):
                review = check_plan(candidate)
                if review.status != 'complete' and review.eligible_indexes:
                    scored = [(i, candidate['routes'][i].get('score')) for i in review.eligible_indexes]
                    if all(type(score) in (int, float) for _, score in scored):
                        best = max(scored, key=lambda entry: entry[1])[0]
                        candidate['recommended'] = candidate['routes'][best]
                        review = check_plan(candidate)
                if review.status == 'complete':
                    travel_tool_result = candidate
                    verified_routes_md = _render_routes(candidate, request.origin, request.destination)
                    if other_tools_called and travel_message and len(travel_message.strip()) > 30:
                        travel_message = verified_routes_md + "\n\n---\n\n" + travel_message
                    else:
                        travel_message = verified_routes_md
                else:
                    travel_tool_result = None
            else:
                travel_tool_result = None
            if travel_tool_result is None:
                travel_message = '本次路线观测未通过校验，暂不展示具体路线、时间、费用或碳排；请重新查询。'
                context = current_run()
                if context is not None:
                    context.completion_status = 'partial'

        # Reconcile GlobalPlan & evolve cross-turn Reflexion lessons
        reflexion_summary = None
        if use_cog and global_plan is not None:
            reflexion_summary = reconcile_plan_and_evolve(
                global_plan,
                result,
                user_id=user_id,
                message=message,
                store=reflexion_store,
                reflection_obj=captured_reflection.get("obj"),
            )

        # Attach real belief projection + adaptive behavior scaffold so TheoryShowcase lights up on flexible turns too
        pinfo = {
            "model": {"success": bool(result.get("success")), "error_code": result.get("error_code")},
        }
        try:
            from agent import turn_memory as _tm_react
            _msg_str = str(message or "")
            _is_pure_recall = bool(
                _tm_react.personal_history_only(_msg_str)
                or (
                    re.search(r"刚才|刚刚|前面|上轮|上一轮|之前说|说过|说的|提过|还记得", _msg_str)
                    and re.search(r"我|我家|咱们|我们", _msg_str)
                    and re.search(r"什么|多少|几|哪|吗|？|\?", _msg_str)
                    and not re.search(r"最新|实时|联网|搜索|推荐|规划|安排|帮我|怎么|如何", _msg_str)
                )
            )
        except Exception:
            _is_pure_recall = False
        _msg_str_fact = str(message or "")
        _is_pure_fact_query = bool(
            not _is_pure_recall
            and travel_tool_result is None
            and re.search(r"标准|电价|水价|气价|补贴|政策|规定|条例|指南|定义|是什么|多少钱|怎么算|几档|峰谷|排放因子", _msg_str_fact)
            and not re.search(r"制定|规划|方案|帮我省|怎么省|推荐.*行动|打卡|安排|怎么去|路线|出行", _msg_str_fact)
        )
        if not _is_pure_recall and not _is_pure_fact_query:
            if global_plan is not None:
                pinfo["execution_plan"] = global_plan.to_dict()
            if reflexion_summary is not None:
                pinfo["reflexion"] = reflexion_summary
        try:
            from user_profile.belief_ledger import ScopedBeliefStore
            bproj = ScopedBeliefStore().project(user_id, domain=eff_domain)
            if bproj is not None:
                pinfo["belief_projection"] = bproj.to_summary_dict()
        except Exception:
            pass
        if not _is_pure_recall and not _is_pure_fact_query:
            try:
                from agent.behavior_closure import select_behavior_scaffold
                st = (profile.get("eco_profile") or {}).get("behavior_stage") or "准备"
                bkey = "commute_transit" if eff_domain == "travel" else "home_reduce_electricity"
                msg_probe = str(travel_message or "") + " " + str(message or "")
                if eff_domain == "travel":
                    inferred_action_id = (
                        "cycling" if any(k in msg_probe for k in ("骑行", "单车")) else
                        "walk_short_trip" if "步行" in msg_probe else
                        "hsr_over_flight" if any(k in msg_probe for k in ("高铁", "动车")) else
                        "transit"
                    )
                else:
                    inferred_action_id = (
                        "ac_clean_filter" if "滤网" in msg_probe else
                        "ac_temp_up_1c" if "空调" in msg_probe else
                        "water_heater_off_peak" if "热水器" in msg_probe else
                        "washer_full_load" if "洗衣机" in msg_probe else
                        "fridge_temp_setting" if "冰箱" in msg_probe else
                        "water_bathing_shorter" if any(k in msg_probe for k in ("淋浴", "洗澡", "节水")) else
                        "unplug_standby"
                    )
                pinfo["behavior_scaffold"] = select_behavior_scaffold(
                    stage=st,
                    primary_action_id=inferred_action_id,
                    primary_action_title=global_plan.goal[:40] if global_plan else "低碳行动微步",
                    behavior_key=bkey,
                    user_id=user_id,
                )
            except Exception:
                pass

        trace.add(
            "react", "三范式认知循环结束" if use_cog else "ReAct 循环结束",
            {
                "steps": result.get("steps", 0),
                "tool_calls": len(result.get("tool_calls", [])),
                "parallel_batches": result.get("parallel_batches", 0),
                "unlocked_tools": result.get("unlocked_tools", []),
                "replan_count": global_plan.replan_count if global_plan else 0,
                "success": result.get("success"),
            },
            status="done" if result.get("success") else "error",
        )

        react_suggestions = (
            ["调整出行偏好权重", "换一条备选路线", "记录本次低碳出行"]
            if eff_domain == "travel"
            else ["把这条算进我家节能方案", "查看今日低碳微行动", "还有更省心的替代方式吗"]
        )
        return EnhancedAgentResponse(
            message=travel_message,
            conversation_id=conversation_id,
            intent="react",
            suggestions=react_suggestions,
            knowledge_refs=react_knowledge_refs[:6],
            timestamp=get_current_datetime(),
            tool_result=travel_tool_result,
            personalization_info=pinfo,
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

    def _react_system_prompt(self, progressive_pruned: bool = False) -> str:
        """ReAct 的 system prompt —— 委托统一人格+护栏底座(system_prompt.py),
        再拼接动态工具列表,提高 LLM 调对工具的概率。
        当 progressive_pruned=True 时,工具 schema 已由 API `tools` 字段按需提供,
        仅保留精简 2 行指引,避免重复倾倒全部工具描述浪费 1.5k-3k 输入 token。"""
        from agent.system_prompt import build_react_system_prompt

        if progressive_pruned:
            tool_lines = [
                "- 本轮可用工具与参数 schema 已通过 API `tools` 字段按需提供，请严格按 schema 调用，不猜测未声明参数。",
                "- 如需未列出的领域或 MCP 工具，先调用 `discover_tools` 按需解锁后再执行。",
            ]
            return build_react_system_prompt(tool_lines)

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
        profile_overlay: Optional[dict] = None, cancel_event=None, final_report: bool = False,
        plan_stage: Optional[str] = None,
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
            load_history=lambda cid: self._history_for_turn(cid, message, user_id),
            context_pack=lambda *args, **kw: self._context_pack_for_turn(*args, **kw, recall_trace=trace),
            response_factory=EnhancedAgentResponse, logger=_log,
        )
        options = EnergyOptions(profile_mining_meta, llm_truly_available, auto_intake,
                                apply_message_hints, profile_overlay, final_report, plan_stage)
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
            import re as _re_skip
            wants_final = bool(_re_skip.search(r'完整.*报告|(?:html|HTML).*报告|生成完整', message or ''))
            return self._handle_energy_planning(user_id, self._energy_task_message(state, user_id, conversation_id),
                conversation_id, intent_result, llm_truly_available=llm_truly_available, trace=trace, auto_intake=False,
                apply_message_hints=False, profile_overlay=state.get('household_preview') if not can_save else None,
                final_report=wants_final, plan_stage='confirmed' if wants_final else 'draft')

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
            apply_message_hints=False, profile_overlay=overlay, final_report=False, plan_stage='draft')

    def _parse_household_hints(self, message: str, *, energy_context: bool = False) -> dict:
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
        from user_profile.conversation_facts import extract_priority_preference, one_turn_priority
        priority = extract_priority_preference(msg, energy_context=energy_context)
        if priority:
            hints["priority"] = priority
        elif energy_context and (temporary := one_turn_priority(msg)):
            hints["turn_priority"] = temporary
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
            _diff_cn = {"easy": "容易", "medium": "适中", "hard": "进阶"}.get(str(top.difficulty).strip().lower(), str(top.difficulty))
            meta.append(f"难度 {_diff_cn}")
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
        from agent.tools.extended import TravelPlanningTool
        state_store = getattr(self, '_dialogue_store', None)
        profile_manager = getattr(self, 'profile_manager', None)
        generator = getattr(self, 'response_generator', None)
        services = ItineraryServices(
            load_state=state_store.load if state_store is not None else None,
            load_profile=lambda uid: profile_manager.get_profile(uid, refresh=True),
            load_history=lambda cid: self._history_for_turn(cid, message, user_id),
            generate_candidate=getattr(generator, 'generate_with_llm', None) if getattr(self, 'use_llm', False) else None,
            carbon_block=self._build_itinerary_carbon_block,
            response_factory=AgentResponse, logger=_log,
            load_continuation=lambda reference: resolve_continuation(state_store.path, user_id, conversation_id, reference),
            current_location=user_location,
            route_tool_factory=lambda point, budget: ArrivalPlanningTool(point, budget),
            intercity_tool_factory=TravelPlanningTool,
        )
        return run_domain(ItineraryHandler(services, request), DomainInvocation(
            user_id, conversation_id, message, trace, cancel_event, wiki_context))

    def _handle_travel_planning(self, user_id, message, conversation_id, intent_result, user_city=None, user_location=None, *, cancel_event=None, trace=None, wiki_context=None):
        """Delegate travel turns to the Multi-Skill TravelHarness orchestrator."""
        from agent.travel.harness import run_travel_with_harness
        return run_travel_with_harness(
            self, user_id, message, conversation_id,
            user_city=user_city, user_location=user_location,
            cancel_event=cancel_event, trace=trace, wiki_context=wiki_context,
            tool_factory=lambda: _get_module('tools')(),
            response_factory=AgentResponse, logger=_log,
        )

    # ========== 出行澄清问卷(P18) ==========

    def _pending_intake_suffix(self, state) -> str:
        """插话之后,把还在等答案的那一项再问一遍(出行/节能通用)。"""
        if state.get('active_domain') == 'energy':
            return self._pending_energy_intake_suffix(state)
        if state.get('active_domain') == 'travel':
            return self._pending_travel_intake_suffix(state)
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

    def _edited_travel_intake(self, state, demand, user_id, conversation_id, intent_result):
        """Retain unanswered fields without treating a day edit as a form answer."""
        from agent.travel.intake import compute_queue, slot_ordinal
        from agent.travel.state import request_state_for_task
        from agent.routing.dialogue_act import clear, set_slot_filling

        task = state['task_envelopes']['travel']
        model = task['itinerary']
        intake = state['travel_intake']
        request = request_state_for_task(task)
        if demand.itinerary_change.get('op') == 'set_duration':
            queue = compute_queue(request, collected=intake.get('collected'))
            if not queue and model['duration_days'] > 1 and not model.get('trip_style') and not model.get('journey'):
                queue = ['trip_style']
            if not queue:
                state.pop('travel_intake', None)
                clear(state)
                return None
            if queue[0] != intake['queue'][0]:
                intake['attempts'] = 0
            intake['queue'] = queue
            set_slot_filling(state, 'travel', queue[0], attempts=intake.get('attempts', 0),
                             asked_at=intake.get('updated_at'), queue=queue, question_no=slot_ordinal(queue[0]))
        lines = []
        for day in range(1, model['duration_days'] + 1):
            stops = (model.get('day_stops', {}).get(str(day)) or {}).get('stops')
            lines.append(f"第{day}天｜" + (' → '.join(stops) if stops else model.get('base_city') or '待补充'))
        summary = '已更新行程草稿，还没有查询路线。\n' + '\n'.join(lines)
        if intake['queue'] == ['trip_style']:
            response = self._travel_style_question(task, request, state, user_id, conversation_id, intent_result)
            response.message = summary + '\n\n' + response.message
        else:
            response = self._travel_intake_response(
                summary + self._pending_travel_intake_suffix(state), user_id, conversation_id, intent_result, state)
        response.tool_result = {'request_kind': 'itinerary', 'travel_stage': 'intake'}
        return response

    def _travel_style_question(self, task, request, state, user_id, conversation_id, intent_result):
        from agent.travel.styles import options
        try:
            profile = self.profile_manager.get_profile(user_id)
        except Exception:
            profile = {}
        response = self._travel_intake_response(
            '这趟旅行想怎么逛？先选一个方向，再逐站确认。你点名的景点会保留，也可以选自由组合。',
            user_id, conversation_id, intent_result, state)
        response.personalization_info.update(trip_styles=options(task, request, profile),
            offer_budget=request.get('accommodation_request') in ('recommend', '推荐'),
            nightly_limit=state['travel_intake'].get('nightly_limit'))
        return response

    def _handle_travel_intake(self, user_id, message, conversation_id, state, intent_result, trace=None, *, user_location=None):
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
        from agent.travel.styles import choice, nightly_limit

        def _inherited_prefix():
            fields = task.pop('session_inherited_fields', None)
            if not fields:
                return ''
            if store is not None:
                state.setdefault('task_envelopes', {})['travel'] = task
                store.save(user_id, conversation_id, state)
            from agent.travel.intake import confirmed_summary
            summary_line = confirmed_summary(request_state)
            if not summary_line:
                return ''
            return f'已沿用本会话刚才确认的条件（{summary_line}；如需修改出发地、日期或住宿可随时直接说）。\n\n'

        def ask_style(lead_prefix=''):
            if (request_state.get('days') or 0) < 2 or not task.get('task_id') or not request_state.get('origin'):
                return None
            model = task.get('itinerary') or {}
            if model.get('trip_style') or model.get('journey') or not request_state.get('city'):
                return None
            now = get_current_datetime()
            limit = nightly_limit(message) or (intake or {}).get('nightly_limit') or nightly_limit(task.get('goal'))
            state['travel_intake'] = {'nightly_limit': limit, 'queue': ['trip_style'], 'city': request_state.get('city'),
                                      'updated_at': now, 'collected': collected if intake else {}}
            set_slot_filling(state, 'travel', 'trip_style', asked_at=now, queue=['trip_style'])
            result = self._travel_style_question(task, request_state, state, user_id, conversation_id, intent_result)
            if lead_prefix:
                result.message = lead_prefix + result.message
            if trace is not None:
                trace.add('plan', '等待选择旅行风格', {'summary': '仅提供行程方向，待选择后核验景点。'})
            return result

        if intake is not None:
            collected = dict(intake.get('collected') or {})
            queue = [field for field in (intake.get('queue') or []) if isinstance(field, str)]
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
            if queue == ['trip_style']:
                style = choice(message)
                if style:
                    from agent.travel.intake import ensure_itinerary_model
                    task = ensure_itinerary_model(task, city=request_state.get('city'), days=request_state.get('days'))
                    model = task['itinerary']
                    model['trip_style'] = style
                    limit = nightly_limit(message) or intake.get('nightly_limit') or nightly_limit(task.get('goal'))
                    if limit:
                        model['nightly_limit'] = limit
                    state['task_envelopes']['travel'] = task
                    state.pop('travel_intake', None)
                    clear_dialogue_act(state)
                    if store is not None:
                        store.save(user_id, conversation_id, state)
                    if trace is not None:
                        trace.add('plan', '应用本次旅行偏好', {'summary': '保留指定地点，按所选方向推荐其余候选。', 'style': style})
                    return None
                if not bucket_values(parse_answer(message, None, request_state)):
                    attempts = int(intake.get('attempts') or 0) + 1
                    if attempts >= MAX_INTAKE_ATTEMPTS:
                        state.pop('travel_intake', None)
                        clear_dialogue_act(state)
                        if store is not None:
                            store.save(user_id, conversation_id, state)
                        return None
                    response = ask_style()
                    state['travel_intake']['attempts'] = attempts
                    return response
                queue = []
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
            # Recompute after each answer: confirming a one-day trip removes the
            # hotel question, while changing the trip can add a needed slot.
            request_state = request_state_for_task(task)
            remaining = compute_queue(request_state, collected=collected)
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
                                          'nightly_limit': nightly_limit(message) or intake.get('nightly_limit'),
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
                trace.add('plan', '出行条件已补齐', {'summary': '基础出行条件已收齐。'})
            return ask_style()
        if not intake_auto_enabled():
            return None
        if not is_trip_request(request_state, message):
            from agent.travel.intake import city_choice, city_question
            if (state.get('last_decision') or {}).get('rule') == 'explicit_route':
                hint = city_choice(task, request_state, message, user_location)
                if hint:
                    state['pending_city_choice'] = hint
                    return EnhancedAgentResponse(
                        message=city_question(hint['city']),
                        conversation_id=conversation_id, intent='travel_planning', timestamp=get_current_datetime(),
                        personalization_info={'travel_intake_queue': ['origin']})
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
        if is_skip_message(message):
            # A known duration alone does not establish departure/date/lodging.
            # Only the user's explicit skip authorizes a provisional plan.
            return None
        inherited_note = _inherited_prefix()
        queue = compute_queue(request_state)
        if not queue:
            return ask_style(inherited_note)
        now = get_current_datetime()
        from agent.travel.intake import city_of
        state['travel_intake'] = {'queue': queue, 'collected': {}, 'attempts': 0,
                                  'updated_at': now, 'city': city_of(request_state)}
        from agent.routing.dialogue_act import set_slot_filling
        set_slot_filling(state, 'travel', queue[0], attempts=0, asked_at=now, queue=queue,
                         question_no=slot_ordinal(queue[0]))
        question = ask_question(queue[0], request_state, remaining=len(queue))
        intro = inherited_note + ('收到，帮你把这趟行程安排明白。先确认几个关键条件（一次问一个；'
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
        recent_memories = [r['content'] for r in self._recall_memories(message, user_id, limit=3)]
        conversation_history = self._history_for_turn(conversation_id, message, user_id)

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

    def _live_search_section(self, message: str, rag_results, intent_result, trace, *, out_items=None) -> str:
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
        if isinstance(out_items, list):
            out_items.extend(items)
        lines = []
        for i, item in enumerate(items, 1):
            when = f"({item['published_date']})" if item.get("published_date") else ""
            tier_tag = "[官方权威]" if item.get("authority_tier") == "tier_a_official" else ""
            lines.append(f"[联网 {i}]{tier_tag}{when} {item['title']}\n  {item['content'][:240]}\n  原文: {item['url']}")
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
        """Only admitted structured records enter a model context."""
        from memory.structured import StructuredMemory
        return [f"[{item['kind']}:{item['memory_key']}] {item['value']}"
                for item in StructuredMemory().recall(user_id, limit=3)]

    def _recall_memories(self, query: str, user_id: str, limit: int = 5, *, domain='general') -> List[Dict[str, Any]]:
        """Read once per lookup. A valid empty result is authoritative."""
        from memory.archive_search import memory_owner
        if not memory_owner(user_id):
            return []
        from memory.structured import StructuredMemory
        import json
        out: List[Dict[str, Any]] = []
        seen: set[str] = set()
        if user_id and user_id != 'anonymous':
            try:
                from memory.codex_memory import get_codex_memory_service
                recalled = get_codex_memory_service().recall_for_turn(
                    user_id, query, limit=max(3, limit), domain=domain)
                tier0 = recalled.get('tier0_summary') or ''
                if tier0:
                    out.append({
                        'type': 'tier0_summary', 'version': recalled.get('tier0_version', 0),
                        'content': tier0,
                        'importance': 1.0,
                        'source_ref': f"codex:tier0:v{recalled.get('tier0_version', 1)}",
                        'updated_at': '',
                    })
                    seen.add(tier0[:80])
                history_query = turn_memory.history_subject(query)
                if history_query:
                    hits = get_codex_memory_service().deep_search(
                        user_id=user_id, query=history_query, partition='archive', limit=2)
                    for hit in hits.get('archive_hits') or []:
                        excerpt = hit.get('excerpt')
                        if excerpt and excerpt[:80] not in seen:
                            out.append({'type': 'archived_user_statement', 'content': excerpt,
                                        'updated_at': hit.get('timestamp', ''), 'importance': 0.7,
                                        '_rank_relevance': 0.7,
                                        'source_ref': 'history:' + str(hit.get('timestamp', ''))[:10]})
                            seen.add(excerpt[:80])
                for item in (recalled.get('items') or [])[:limit]:
                    c = str(item.get('content') or '')
                    if not c or c[:80] in seen:
                        continue
                    seen.add(c[:80])
                    out.append({
                        'type': item.get('partition', 'episodic'),
                        'content': c,
                        'importance': max(0.5, min(1.0, float(item.get('score') or 0.7) * 15.0)),
                        'source_ref': item.get('source_ref', 'cognitive_memory'),
                        'updated_at': item.get('created_at', ''),
                        '_rank_relevance': float(item.get('score') or 0.7),
                    })
                from agent.recall_ranking import rank_recalled, strip_rank_fields
                ranked = strip_rank_fields(rank_recalled(out, history_query=bool(history_query)))
                return ranked[:limit + int(bool(tier0))]
            except Exception as exc:
                _log.debug('codex_memory_recall_fallback: %s', type(exc).__name__)
        try:
            rows = StructuredMemory().search(user_id, query, limit=limit)
            for item in rows[:limit]:
                c = json.dumps(item['value'], ensure_ascii=False)
                if c[:80] in seen:
                    continue
                seen.add(c[:80])
                out.append({
                    'type': item['kind'], 'content': c,
                    'importance': item['confidence'], 'source_ref': item['source_ref'],
                    'updated_at': item['updated_at'],
                })
        except Exception:
            pass
        from agent.recall_ranking import rank_recalled, strip_rank_fields
        ranked = strip_rank_fields(rank_recalled(out))
        return ranked[:limit + int(bool(ranked and ranked[0].get("type") == "tier0_summary"))]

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

        # Chat intent and message length are not evidence of a durable fact.
        # The explicit profile miner and consolidator own structured admission.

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
                               domain='general', include_memories=True, recall_trace=None):
        """Shared bounded data contract; a fresh session cannot inherit an old task."""
        from agent.context_pack import build_context_pack
        from agent.routing.task_context import task_prompt_message
        from user_profile.domains import profile_memory_context
        store = getattr(self, '_dialogue_store', None)
        task = None
        if store is not None and conversation_id:
            _loaded_dialogue = store.load(user_id, conversation_id)
            task = task_prompt_message(_loaded_dialogue, domain,
                                       user_id=user_id, conversation_id=conversation_id)
        else:
            _loaded_dialogue = {}
        working = ''
        try:
            from memory.working import get_working_memory
            working = get_working_memory().snapshot_for_prompt(user_id, conversation_id=conversation_id)
        except Exception:
            _log.warning('Working context unavailable for this turn')
        if _loaded_dialogue:
            try:
                from agent.routing.task_stack import suspended_tasks_prompt_note
                _susp_note = suspended_tasks_prompt_note(_loaded_dialogue, user_id=user_id, conversation_id=conversation_id)
                if _susp_note:
                    working = (_susp_note + '\n' + working).strip() if working else _susp_note
            except Exception:
                pass
        if conversation_id:
            try:
                from memory.session_state import SessionStateStore
                session_state = SessionStateStore().prompt(user_id, conversation_id)
                working = (session_state + '\n' + working).strip() if session_state else working
            except Exception:
                _log.warning('Session state unavailable for this turn')
        memories = []
        if include_memories:
            try:
                memories = self._recall_memories(message, user_id, limit=3, domain=domain)
            except Exception:
                _log.warning('Long-term context unavailable for this turn')
        experience = []
        try:
            from agent.experience import ExperienceStore
            lesson_domain = ('travel' if any(term in message for term in
                             ('出行', '路线', '怎么走', '通勤', '骑行', '公交', '地铁')) else domain)
            experience = ExperienceStore().recall(lesson_domain, message)
        except Exception:
            _log.warning('Verified experience context unavailable for this turn')
        turn_memory.record_recall(recall_trace, memories)
        from agent.context_budget import current_plan as _context_plan
        _plan = _context_plan()
        profile_domain = domain if domain in ("travel", "energy", "home_energy", "diet", "diet_consumption") else None
        return build_context_pack(user_id=user_id, conversation_id=conversation_id, task=task,
                                  working_memory=working, memories=memories,
                                  profile=profile_memory_context(profile, domain=profile_domain), wiki=wiki, knowledge=knowledge,
                                  experience=experience, max_chars=_plan.pack_max_chars,
                                  budget=_plan.summary())

    def get_conversation_history(self, conversation_id: str) -> List[Dict]:
        """获取对话历史"""
        return self.short_term_memory.get_conversation_history(conversation_id)

    def _history_for_turn(self, conversation_id, message, user_id):
        from server.stream_runs import continuation_history
        history = self._recent_conversation_history
        fragment = continuation_history(user_id, conversation_id)
        safe_fragment = turn_memory.visible_history(user_id, fragment) if fragment else []
        if fragment and safe_fragment != fragment:
            return []
        # Select earlier constraints with the user's question instead of the
        # generic continue instruction. Apply withdrawals before this query.
        query = safe_fragment[0]['content'] if len(safe_fragment) == 2 else message
        if getattr(history, '__func__', None) is GreenAgent._recent_conversation_history:
            prepared = history(conversation_id, query=query, user_id=user_id)
        else:
            prepared = history(conversation_id)
        if safe_fragment:
            return self._compact_history([*prepared, *safe_fragment], query=query)
        return prepared

    def _recent_conversation_history(self, conversation_id: str, keep_turns: int = 6, query: str = "",
                                     *, user_id=None) -> List[Dict]:
        """Shared bounded history: full rounds and query-aware sourced older user constraints."""
        memory = getattr(self, "short_term_memory", None)
        if memory is None or not conversation_id:
            return []
        keep_last_n = max(1, int(keep_turns)) * 2
        reader = getattr(memory, 'get_archived_history', None)
        owner = (getattr(memory, 'metadata', {}).get(conversation_id) or {}).get('user_id')
        if user_id and owner and user_id != owner:
            return []
        known_owner = owner
        owner = user_id or owner
        if callable(reader) and owner:
            try:
                history = reader(conversation_id, user_id=owner)
            except LookupError:
                # A new session can be routed before its first durable write.
                # Never substitute an unowned hot window on an archive miss.
                if known_owner:
                    raise
                return []
        else:
            history = memory.get_conversation_history(conversation_id, limit=max(50, keep_last_n))
        history = turn_memory.visible_history(owner, history)
        return self._compact_history(history, keep_last_n=keep_last_n, query=query)

    def _company_worker(self, department, handler):
        """AGENT_COMPANY=on wraps a domain handler in the company ticket layer (off by default)."""
        if os.environ.get("AGENT_COMPANY", "off").strip().lower() not in ("1", "true", "on", "yes"):
            return handler
        try:
            from agent.company.delegate import run_department
        except Exception:
            return handler

        def worker(*args, **kwargs):
            return run_department(department, handler, self, args, kwargs)

        worker.__name__ = getattr(handler, "__name__", department)
        return worker

    def _compact_history(self, history: List[Dict], keep_last_n: int = 12, query: str = "") -> List[Dict]:
        """Use the modern pair-aware contract with a window-derived history budget."""
        from agent.context_compactor import prepare_history
        from agent.context_budget import current_plan as _context_plan
        return prepare_history(
            history,
            keep_turns=max(1, (int(keep_last_n) + 1) // 2),
            budget_tokens=_context_plan().history_budget_tokens,
            query=query,
        )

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
        from memory.session_state import SessionStateStore
        SessionStateStore().forget_conversation(conversation_id)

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
