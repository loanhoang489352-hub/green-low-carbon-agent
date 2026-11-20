"""Warm the existing agent after HTTP has bound, without blocking liveness."""
import logging
import os
import threading


def start_warmup(getter, enabled=None):
    enabled = os.environ.get('AGENT_WARMUP', 'true') if enabled is None else enabled
    if str(enabled).strip().lower() in ('0','false','no','off'):
        return None

    def warm():
        try:
            getter()  # Existing getter owns publication, locking and readiness.
        except Exception as error:
            logging.getLogger(__name__).warning('Agent background warmup failed: %s', type(error).__name__)

    thread = threading.Thread(target=warm,name='green-agent-warmup',daemon=True)
    thread.start()
    return thread
