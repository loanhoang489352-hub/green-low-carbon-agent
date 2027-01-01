"""Initial account profile shared by HTTP login and explicit registration."""
from datetime import datetime


def registration_profile(user_id, account_id, user_info=None, *,
                         knowledge_level="intermediate", communication_style="balanced"):
    return {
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
            "knowledge_level": knowledge_level,
            "behavior_stage": "意向",
            "awareness_level": user_info.get("eco_awareness", "medium")
            if user_info
            else "medium",
            "primary_interests": user_info.get("interests", []) if user_info else [],
            "action_history": [],
            "completed_actions": [],
        },
        "communication_style": communication_style,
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
