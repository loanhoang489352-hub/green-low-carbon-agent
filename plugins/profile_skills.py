"""Mount both executable profile skills through the existing plugin loader."""
from agent.skills.profile_intake_skill import ProfileIntakeSkill
from agent.skills.profile_mining_skill import ProfileMiningSkill


def register(api):
    api.register_skill(ProfileMiningSkill())
    api.register_skill(ProfileIntakeSkill())
