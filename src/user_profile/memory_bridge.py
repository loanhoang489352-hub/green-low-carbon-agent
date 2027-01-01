"""Project confirmed profile context into replaceable working memory."""
from user_profile.domains import profile_memory_context


def sync_profile_memory(manager, user_id, receipt, working_memory=None, long_term_memory=None):
    """Optional hook after a successful profile transaction.

    Working memory receives a replaceable current snapshot. The authoritative
    profile and evidence-gated structured memory supply durable facts; a generic
    prose reminder must not be promoted into long-term memory.
    """
    if not user_id or user_id == "anonymous" or not receipt.get("saved") or not receipt.get("updated_fields"):
        return {"working": False, "long_term": False}
    profile = manager.get_profile(user_id, refresh=True)
    snapshot = profile_memory_context(profile)
    result = {"working": False, "long_term": False}
    if working_memory is not None:
        result["working"] = bool(working_memory.set(user_id, "profile.confirmed", snapshot,
            agent_name="profile_mining", importance=.5))
    return result
