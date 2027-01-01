"""Loop harness: a decision must be admitted before it can reach an adapter."""
import json
from dataclasses import dataclass

from agent.loop.actions import ACTIONS, MODEL_QUERY_MAX


class LoopRejected(ValueError):
    """A decision was refused by the harness; nothing is executed for it."""


@dataclass(frozen=True)
class Decision:
    action: str
    arguments: dict
    origin: str = 'rules'
    reason: str = ''
    after_empty: bool = False


def canonical(arguments):
    return json.dumps(arguments, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


class Harness:
    def __init__(self, *, max_actions=4, max_model_actions=2):
        self.max_actions = max_actions
        self.max_model_actions = max_model_actions

    def admit(self, decision, taken=(), *, required=()):
        """Return the decision when it is allowed; raise LoopRejected otherwise.

        `taken` are the decisions already admitted for this turn, `required`
        the action names the rules insist on.
        """
        if not isinstance(decision, Decision) or decision.origin not in ('rules', 'model'):
            raise LoopRejected('malformed decision')
        if not isinstance(decision.action, str):
            raise LoopRejected('malformed action')
        spec = ACTIONS.get(decision.action)
        if spec is None:
            raise LoopRejected('unregistered action')
        if decision.origin == 'model' and (not spec.model_selectable or decision.action in required):
            raise LoopRejected('action is not model selectable')
        if type(decision.after_empty) is not bool or (decision.after_empty and (
                decision.origin != 'model' or not taken or taken[-1].origin != 'model')):
            raise LoopRejected('invalid branch dependency')
        if decision.origin == 'model' and any(item.action == decision.action for item in taken):
            raise LoopRejected('action already planned')
        if not isinstance(decision.arguments, dict):
            raise LoopRejected('arguments must be an object')
        from agent.tool_dispatcher import _validate_value
        try:
            _validate_value(decision.arguments, spec.parameters)
        except ValueError as error:
            raise LoopRejected('invalid arguments: ' + str(error)[:120]) from None
        if decision.origin == 'model' and (not decision.arguments.get('query', '').strip()
                                           or len(decision.arguments.get('query', '')) > MODEL_QUERY_MAX):
            raise LoopRejected('model query is too long')
        if (decision.action, canonical(decision.arguments)) in {(item.action, canonical(item.arguments))
                                                               for item in taken}:
            raise LoopRejected('duplicate action')
        if len(taken) >= self.max_actions:
            raise LoopRejected('action cap reached')
        if (decision.origin == 'model'
                and sum(1 for item in taken if item.origin == 'model') >= self.max_model_actions):
            raise LoopRejected('model action cap reached')
        return decision
