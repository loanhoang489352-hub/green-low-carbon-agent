"""Single-use logical admission shared by a domain and its native request.

Reservations contain no request data. A copied context shares the same locked
reservation, so it cannot grant a second native request a free admission.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock

from agent.run_context import current_run, checkpoint_current_run, RunScopeError


@dataclass
class _Reservation:
    budget: object
    active: bool = True
    consumed: bool = False
    lock: object = field(default_factory=Lock)

    def consume(self, budget):
        with self.lock:
            if self.active and not self.consumed and self.budget is budget:
                self.consumed = True
                return True
            return False


_reservation = ContextVar('green_agent_model_reservation', default=None)


def _budget(explicit=None):
    checkpoint_current_run()
    context = current_run()
    if context is not None:
        if explicit is not None and explicit is not context.budget:
            raise RunScopeError('model admission must reuse the current run budget')
        reservation = _reservation.get()
        if reservation is not None:
            with reservation.lock:
                if reservation.active and reservation.budget is not None and reservation.budget is not context.budget:
                    raise RunScopeError('model reservation belongs to another budget')
        return context.budget
    if explicit is not None:
        return explicit
    reservation = _reservation.get()
    if reservation is not None:
        with reservation.lock:
            if reservation.active:
                return reservation.budget
    return None


def _check(budget):
    if budget is not None:
        budget.check_time()
    checkpoint_current_run()


@contextmanager
def reserve_model_call(budget=None):
    """Pre-admit one domain/proxy call; unused admissions are not refunded."""
    selected = _budget(budget)
    if selected is not None:
        selected.before_model()
    reservation = _Reservation(selected)
    token = _reservation.set(reservation)
    try:
        yield
        _check(selected)
    finally:
        with reservation.lock:
            reservation.active = False
        _reservation.reset(token)


@contextmanager
def native_model_call():
    """Admit a real logical native request, enclosing its existing retries."""
    budget = _budget()
    reservation = _reservation.get()
    if budget is not None:
        if reservation is None or not reservation.consume(budget):
            budget.before_model()
    yield
    _check(budget)
