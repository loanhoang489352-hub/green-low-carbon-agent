"""Project the current profile into working memory and safe long-term pointers."""
from user_profile.domains import profile_memory_context


def sync_profile_memory(manager, user_id, receipt, working_memory=None, long_term_memory=None):
    """Optional hook after a successful profile transaction.

    Working memory receives a replaceable current snapshot. Long-term memory
    receives changed field *references*, so it cannot revive old family facts
    after a correction. Short-term conversation messages remain in their own
    store. Callers should retrieve the authoritative profile before answering.
    """
    if not user_id or user_id == "anonymous" or not receipt.get("saved") or not receipt.get("updated_fields"):
        return {"working": False, "long_term": False}
    profile = manager.get_profile(user_id, refresh=True)
    snapshot = profile_memory_context(profile)
    result = {"working": False, "long_term": False}
    if working_memory is not None:
        result["working"] = bool(working_memory.set(user_id, "profile.confirmed", snapshot,
            agent_name="profile_mining", importance=.5))
    if long_term_memory is not None:
        paths = ", ".join(str(field) for field in receipt["updated_fields"][:20])
        result["long_term"] = bool(long_term_memory.add_memory(user_id,
            "用户已更新画像字段：" + paths + "。回答前请读取当前主画像，使用最新确认值。",
            memory_type="profile_reference", importance=.6, tags=["profile_reference", "current_profile"]))
    return result
