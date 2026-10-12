"""Runtime counterpart of skills/profile-intake/SKILL.md, used by onboarding."""
from agent.skills.skill import Skill, SkillContext
from agent.tools.base import ToolResult


class ProfileIntakeSkill(Skill):
    name = "profile_intake"
    name_cn = "初始画像采集"
    description = "根据用户自愿填写的渐进问卷，校验并保存分域初始画像、确认来源与跳过状态。"
    category = "lifestyle"
    version = "2.0.0"
    when_to_use = "初始画像/问卷/完善资料/重新填写"
    allowed_tools = []

    @property
    def tools(self):
        return []

    def execute(self, context: SkillContext):
        if not context.user_id or context.user_id == "anonymous":
            return ToolResult(success=False, error="需登录后保存画像")
        from user_profile.user_profile import UserProfileManager
        from user_profile.onboarding import submit_progressive_onboarding
        manager = context.metadata.get("profile_manager") or UserProfileManager()
        try:
            data = submit_progressive_onboarding(manager, context.user_id,
                context.metadata.get("answers", {}), context.metadata.get("skipped_fields", []))
            from user_profile.memory_bridge import sync_profile_memory
            data["memory_sync"] = sync_profile_memory(manager, context.user_id, data,
                working_memory=context.metadata.get("working_memory"),
                long_term_memory=context.metadata.get("long_term_memory"))
            return ToolResult(success=True, data=data)
        except ValueError as error:
            return ToolResult(success=False, error=str(error), data={"code": "BAD_REQUEST"})
