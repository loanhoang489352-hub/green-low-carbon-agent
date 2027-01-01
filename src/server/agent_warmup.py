"""Warm the existing agent after HTTP has bound, without blocking liveness."""
import logging
import os
import threading


def start_warmup(getter, enabled=None):
    enabled = os.environ.get('AGENT_WARMUP', 'true') if enabled is None else enabled
    if str(enabled).strip().lower() in ('0','false','no','off'):
        return None

    def warm():
        agent = None
        try:
            agent = getter()  # Existing getter owns publication, locking and readiness.
        except Exception as error:
            logging.getLogger(__name__).warning('Agent background warmup failed: %s', type(error).__name__)
            return
        # Preload the reranker so retrieve() applies精排 instead of skipping it on
        # a cold process (the retrieve path intentionally skips synchronous cold
        # loads to avoid blocking the first user turn). Failure only degrades to
        # RRF ordering; it never fails the warm-up or delays readiness.
        rag = getattr(agent, 'rag_engine', None)
        if rag is not None:
            try:
                reranker = rag.reranker
                if reranker is not None and not reranker.is_loaded:
                    reranker.load()
            except Exception as error:
                logging.getLogger(__name__).warning('Reranker warmup failed: %s', type(error).__name__)
        # Warm the local Cypher plan once. Never delay HTTP binding or the
        # agent's readiness, upload user data, or cache evidence across turns.
        if not os.environ.get('NEO4J_USER') or not os.environ.get('NEO4J_PASSWORD'):
            return
        try:
            from urllib.parse import urlsplit
            endpoint = urlsplit(os.environ.get('NEO4J_HTTP_URL', 'http://127.0.0.1:7474'))
            if endpoint.hostname not in ('localhost', '127.0.0.1', '::1'):
                return
            from knowledge.neo4j_projection import retrieve_graph_knowledge
            retrieve_graph_knowledge('公交 地铁 步行 高铁 骑行', limit=2)
        except Exception as error:
            logging.getLogger(__name__).warning('Graph warmup failed: %s', type(error).__name__)

    thread = threading.Thread(target=warm,name='green-agent-warmup',daemon=True)
    thread.start()
    return thread
