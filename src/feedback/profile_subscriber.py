"""
反馈事件订阅者
收到 FEEDBACK_RECEIVED 时更新用户画像(likes/dislikes 反映偏好)
"""

import logging

from events import EventType, get_event_bus

logger = logging.getLogger(__name__)


def _update_profile_preferences(
    user_id: str, feedback_type: str, reason=None, comment=None, message_id=None, manager=None
) -> None:
    """根据反馈调整用户画像的偏好"""
    try:
        from user_profile.user_profile import UserProfileManager

        if not user_id or user_id == "anonymous":
            return
        from copy import deepcopy
        from datetime import datetime, timezone
        from user_profile.feedback_preferences import categories_from_feedback
        pm = manager or UserProfileManager()
        profile = pm.get_profile(user_id, refresh=True)
        prefs = deepcopy(profile.get("eco_profile", {}).get(
            "feedback_preferences",
            {
                "liked_categories": [],
                "disliked_categories": [],
                "last_feedback": None,
            },
        ))
        now = datetime.now(timezone.utc).isoformat()
        events = list(prefs.get("events") or [])
        if "events" not in prefs:
            for key, kind in (("liked_categories", "like"), ("disliked_categories", "dislike")):
                for value in prefs.get(key, []) or []:
                    events.append({"message_id": None, "type": kind,
                                   "categories": categories_from_feedback(value),
                                   "reason": "", "observed_at": prefs.get("last_feedback") or now})
        if message_id and feedback_type in ("like", "dislike", "remove_like", "remove_dislike"):
            events = [event for event in events if not (
                event.get("message_id") == message_id and event.get("type") in ("like", "dislike"))]
        if not feedback_type.startswith("remove_"):
            text = " ".join(str(value) for value in (reason, comment) if value)
            events.append({"message_id": message_id, "type": feedback_type,
                           "categories": categories_from_feedback(text),
                           "reason": str(reason or "")[:250], "observed_at": now})
        prefs["events"] = events[-100:]
        prefs["liked_categories"] = list(dict.fromkeys(category for event in prefs["events"]
            if event["type"] == "like" for category in event.get("categories", [])))
        prefs["disliked_categories"] = list(dict.fromkeys(category for event in prefs["events"]
            if event["type"] == "dislike" for category in event.get("categories", [])))
        prefs["negative_reasons"] = [event.get("reason", "") for event in prefs["events"] if event["type"] == "dislike"]
        prefs["last_feedback"] = now
        pm.update_eco_profile(user_id, {"feedback_preferences": prefs})
        logger.info("[Feedback→Profile] 更新用户 %s 画像: type=%s", user_id, feedback_type)
    except Exception as e:
        logger.exception("[Feedback→Profile] 更新画像失败: %s", e)


def register_feedback_subscribers() -> None:
    """注册反馈事件订阅者(应用启动时调用一次)"""
    bus = get_event_bus()
    bus.subscribe(EventType.FEEDBACK_RECEIVED, _on_feedback_received)
    logger.info("反馈事件订阅者已注册")


def _on_feedback_received(event_type, user_id, feedback_type, reason=None, comment=None, **kwargs):
    """事件回调"""
    _update_profile_preferences(user_id, feedback_type, reason, comment, message_id=kwargs.get("message_id"))
