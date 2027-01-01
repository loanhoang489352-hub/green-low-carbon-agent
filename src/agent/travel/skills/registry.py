"""Registry for composable green low-carbon travel skills."""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

from agent.travel.skills.base import TravelSkill
from agent.travel.skills.catalog import (
    TravelBehaviorClosureSkill,
    TravelCarbonAuditSkill,
    TravelDeliveryPresenterSkill,
    TravelIntentIntakeSkill,
    TravelItineraryOrchestratorSkill,
    TravelPreferenceRankerSkill,
    TravelRouteAcquisitionSkill,
)


class TravelSkillRegistry:
    """In-process registry mapping travel skill names to verified TravelSkill instances."""

    def __init__(self, skills: Optional[Iterable[TravelSkill]] = None) -> None:
        self._skills: Dict[str, TravelSkill] = {}
        for skill in skills or ():
            self.register(skill)

    def register(self, skill: TravelSkill) -> None:
        if not skill.name:
            raise ValueError("TravelSkill.name must be non-empty")
        self._skills[skill.name] = skill

    def get(self, name: str) -> Optional[TravelSkill]:
        return self._skills.get(name)

    def names(self) -> List[str]:
        return list(self._skills.keys())

    def specs(self) -> List[Dict[str, object]]:
        return [s.spec_dict() for s in self._skills.values()]


def default_travel_skill_registry() -> TravelSkillRegistry:
    """Construct the canonical 7-skill green low-carbon travel registry."""
    return TravelSkillRegistry(
        [
            TravelIntentIntakeSkill(),
            TravelRouteAcquisitionSkill(),
            TravelItineraryOrchestratorSkill(),
            TravelCarbonAuditSkill(),
            TravelPreferenceRankerSkill(),
            TravelBehaviorClosureSkill(),
            TravelDeliveryPresenterSkill(),
        ]
    )
