"""
路由模块包
每个模块负责一个资源组的路由:
- system: 健康检查、根路径、metrics
- chat: 聊天接口
- auth: 认证(注册/登录/会话)(P5-D)
- profile: 用户画像 / 个性化 / 统计(P5-D)
- onboarding: 引导流程
- feedback: 反馈
- policy: 政策
- knowledge: 知识库
- settings: API Key 设置(P5-D)
- pet: 宠物养成(任务 1+扩展)(M1/M2/M3 集成)— 默认禁用,见 ENABLE_PET
"""

import os

from .system import register_system_routes
from .chat import register_chat_routes
from .auth import register_auth_routes
from .feedback import register_feedback_routes
from .notes import register_notes_routes
from .onboarding import register_onboarding_routes
from .profile import register_profile_routes
from .policy import register_policy_routes
from .settings import register_settings_routes
from .reports import register_report_routes
from .admin import register_admin_routes
from .skills import register_skill_market_routes
from .runs import register_run_routes


def register_all_routes(registry) -> None:
    """注册所有路由

    ENABLE_PET: 是否注册宠物路由(default false,2026-06-14 用户撤销 UI 后设置)
    - false: pet router 不注册(后端 PetEngine 仍可 import / 调,但无 HTTP 入口)
    - true:  恢复 19 端点(后续重做前端 UI 时设 true)
    ENABLE_ENERGY: 是否注册节能规划路由(default true,P12.2 上线)
    """
    register_system_routes(registry)
    from .maps import register_map_routes
    register_map_routes(registry)
    register_chat_routes(registry)
    register_auth_routes(registry)
    register_feedback_routes(registry)
    register_notes_routes(registry)
    from .behavior import register_behavior_routes
    register_behavior_routes(registry)
    from .utility_prefs import register_utility_prefs_routes
    register_utility_prefs_routes(registry)
    register_onboarding_routes(registry)
    from .wiki import register_wiki_routes
    register_wiki_routes(registry)
    from .memory import register_memory_routes
    register_memory_routes(registry)
    register_profile_routes(registry)
    register_policy_routes(registry)
    register_settings_routes(registry)
    from .companion import register_companion_routes
    register_companion_routes(registry)
    register_report_routes(registry)
    register_admin_routes(registry)
    register_skill_market_routes(registry)
    register_run_routes(registry)
    if os.environ.get("ENABLE_ENERGY", "true").lower() in ("1", "true", "yes", "on"):
        from .energy import register_energy_routes
        register_energy_routes(registry)
        from .bill_ocr import register_bill_ocr_routes
        register_bill_ocr_routes(registry)
        from .private_sync import register_private_sync_routes
        register_private_sync_routes(registry)
        import logging
        logging.getLogger("server.routers").info(
            "[energy] 8 路由已注册(profile读写/plan/today/complete/stats/actions/delegation)"
        )
    else:
        import logging
        logging.getLogger("server.routers").info(
            "[energy] ENABLE_ENERGY 未启用,节能规划路由不注册"
        )
    if os.environ.get("ENABLE_PET", "false").lower() in ("1", "true", "yes", "on"):
        from .pet import register_pet_routes
        register_pet_routes(registry)
        import logging
        logging.getLogger("server.routers").info("[pet] ENABLE_PET=true,19 路由已注册")
    else:
        import logging
        logging.getLogger("server.routers").info("[pet] ENABLE_PET 未启用,宠物路由不注册")


__all__ = ["register_all_routes"]
