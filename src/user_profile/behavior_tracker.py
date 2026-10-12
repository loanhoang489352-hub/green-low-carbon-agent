"""User-scoped activity tracking with separate estimation and reward ledgers."""

from typing import Dict, Optional
from uuid import uuid4

from carbon.accounting import quantify_behavior
from .carbon_footprint import CarbonFootprintCalculator
from .goal_tracker import GoalReminderSystem
from .achievement_system import AchievementSystem
from .persistence import BehaviorPersistence, get_behavior_persistence


class BehaviorTracker:
    def __init__(self, db_path: str = None):
        self._persistence = BehaviorPersistence(db_path) if db_path is not None else get_behavior_persistence()
        self.db_path = self._persistence.db_path
        # Retained as a calculation compatibility object, never a global report source.
        self.carbon = CarbonFootprintCalculator()
        self.goals = GoalReminderSystem()
        self._goals_by_user = {}
        self.achievements = AchievementSystem()

    def _record(self, user_id, category, action, amount, unit, behavior_type,
                event_id=None, details=None, reward_action=None):
        result = quantify_behavior(behavior_type, amount, details)
        result["reported_activity"] = {"action": action, "amount": amount, "unit": unit, "details": details or {}}
        receipt = self._persistence.record_carbon_quantification(
            user_id=user_id, event_id=event_id or uuid4().hex, category=category,
            activity_amount=amount, activity_unit=unit, result=result, source="behavior_tracker",
        )
        result = receipt["result"]
        avoided = result.get("avoided_emission_kg")
        points = 0
        # Rewards require a positive comparison and a reported completed activity.
        # Consumption, a generic green claim, and a planned activity earn none.
        if (receipt["created"] and result.get("status") == "estimated"
                and result.get("evidence_level") == "self_reported"
                and avoided is not None and avoided > 0):
            if reward_action in self.achievements.POINTS_RULES:
                reward_amount = 1.0
                if reward_action == "省电1度":
                    reward_amount = result.get("saved_kwh") or 0.0
                reward = self.achievements.earn_points(user_id, reward_action, reward_amount)
                points = reward.get("points_earned", 0)
            # Old target templates are explicitly in CO2, not lifecycle CO2e.
            goals = self._goals_by_user.get(user_id)
            if goals is not None and result.get("gas") == "CO2":
                for goal in goals.get_active_goals():
                    goals.add_reduction(goal["goal_id"], avoided)
        return {
            "action": action, "event_id": receipt["event_id"], "created": receipt["created"],
            "carbon_kg": result.get("actual_emission_kg"),
            "减排量_kg": avoided, "points_earned": points, "quantification": result,
            "reward_basis": "engagement_points_not_carbon_credits",
        }

    def record_travel(self, user_id: str, vehicle: str, distance: float, *, event_id=None, details=None) -> Dict:
        aliases = {"自行车": "bike", "步行/骑行": "bike", "公共交通": "bus", "私家车": "drive"}
        record = self._record(user_id, "出行", vehicle, distance, "km", aliases.get(vehicle, vehicle),
                              event_id=event_id, details=details)
        return {**record, "distance": distance, "vehicle": vehicle}

    def record_diet(self, user_id: str, food_type: str, weight: float = 1.0, *, event_id=None, details=None) -> Dict:
        record = self._record(user_id, "饮食", food_type, weight, "kg", food_type,
                              event_id=event_id, details=details)
        return {**record, "food_type": food_type, "weight": weight}

    def record_electricity(self, user_id: str, kwh: float, *, event_id=None, details=None) -> Dict:
        record = self._record(user_id, "用电", "用电", kwh, "kWh", "electricity_consumption",
                              event_id=event_id, details=details)
        return {**record, "kwh": kwh}

    def record_green_action(self, user_id: str, action: str, value: float = 1.0, *, event_id=None, details=None) -> Dict:
        action_details = dict(details or {})
        behavior_type = action
        activity_unit = "次"
        if action in {"节电", "省电", "省电1度"}:
            behavior_type = "electricity"
            activity_unit = "kWh"
            reward_action = "省电1度"
        else:
            reward_action = action
        return self._record(user_id, "低碳", action, value, activity_unit, behavior_type,
                            event_id=event_id, details=action_details, reward_action=reward_action)

    def _save_behavior(self, user_id, category, action, value, unit, carbon_kg):
        """Legacy caller: preserve the claim without inferring what its number means."""
        self._persistence.record_event(
            user_id=user_id, event_type=category,
            event_data={"action": action, "value": value, "unit": unit, "carbon_kg_legacy": carbon_kg},
            carbon_impact=carbon_kg,
        )
        if carbon_kg is not None:
            self._persistence.record_carbon(user_id, category, carbon_kg, source="legacy_behavior_tracker")

    def get_carbon_report(self, user_id: str = None, days: int = 30) -> Dict:
        if not user_id:
            return {"error": "需要user_id"}
        return self._persistence.get_carbon_report(user_id, days)

    def get_goals_status(self, user_id: str = None) -> Dict:
        if not user_id:
            return {"error": "需要user_id"}
        goals = self._goals_by_user.setdefault(user_id, GoalReminderSystem())
        return {"goals": goals.get_all_goals(), "statistics": goals.get_statistics(), "reminders": goals.check_reminders()}

    def get_achievements(self, user_id: str = None) -> Dict:
        return self.achievements.get_user_profile(user_id) if user_id else {"error": "需要user_id"}

    def get_summary(self, user_id: str = None) -> Dict:
        if not user_id:
            return {"error": "需要user_id"}
        return {"carbon": self.get_carbon_report(user_id), "goals": self.get_goals_status(user_id),
                "achievements": self.get_achievements(user_id)}

    def create_goal(self, title: str, target_value: float = None, period: str = "weekly",
                    category: str = "comprehensive", *, user_id: str = None) -> Dict:
        if not user_id:
            return {"error": "需要user_id"}
        goals = self._goals_by_user.setdefault(user_id, GoalReminderSystem())
        goal = goals.create_goal(title, target_value, period, category)
        return goals.get_goal_status(goal.goal_id)

    def get_dashboard(self, user_id: str = None) -> Dict:
        if not user_id:
            return {"error": "需要user_id"}
        return {"carbon": self.get_carbon_report(user_id), "goals": self.get_goals_status(user_id),
                "suggestions": [], "achievements": self.get_achievements(user_id)}


_tracker: Optional[BehaviorTracker] = None


def get_tracker() -> BehaviorTracker:
    global _tracker
    if _tracker is None:
        _tracker = BehaviorTracker()
    return _tracker
