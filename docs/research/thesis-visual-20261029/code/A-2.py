def _scope_matches(value, user_id, conversation_id, *, conversation=False):
    if not isinstance(value, Mapping):
        return True
    owner = value.get("user_id")
    if owner is not None and str(owner) != user_id:
        return False
    scope = value.get("conversation_id")
    return not (conversation and scope is not None and str(scope) != conversation_id)
