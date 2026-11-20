"""Apply only a valid short-list ordering; no facts, candidates or amounts can change."""
def apply_review_order(plan, selected):
    if (not isinstance(selected,list) or not 1 <= len(selected) <= 3
            or any(not isinstance(key,str) for key in selected) or len(set(selected)) != len(selected)):
        return False
    by_id={action.id:action for action in plan.actions}
    if not set(selected) <= set(by_id):
        return False
    plan.actions=[by_id[key] for key in selected]+[action for action in plan.actions if action.id not in selected]
    return True
