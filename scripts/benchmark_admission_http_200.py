"""Loopback HTTP burst with synthetic sessions and an isolated GreenAgent.

Only the benchmark process disables its single-source IP rate limiter. This
tests real bearer validation, admission, queueing, execution and snapshot reads.
It never sends model, mapping, production or external network requests.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from http.client import HTTPConnection, HTTPException
import json
import math
import os
import secrets
import sqlite3
import threading
import time

from benchmark_react_200 import isolated_setup


def seed_sessions(users):
    from auth.account_manager import AccountManager, DB_PATH
    manager = AccountManager()
    tokens = {user: secrets.token_urlsafe(24) for user in users}
    now = datetime.now()
    expires = (now + timedelta(minutes=30)).isoformat()
    with closing(sqlite3.connect(DB_PATH)) as db, db:
        for uid, token in tokens.items():
            account = 'test-' + uid
            db.execute("INSERT INTO accounts(account_id,username,password_hash,created_at) VALUES (?,?,?,?)",
                       (account, uid, 'not-a-login', now.isoformat()))
            db.execute("INSERT INTO account_profiles(account_id,user_id,created_at) VALUES (?,?,?)",
                       (account, uid, now.isoformat()))
            db.execute("INSERT INTO user_sessions(session_id,account_id,created_at,expires_at) VALUES (?,?,?,?)",
                       (token, account, now.isoformat(), expires))
    return manager, tokens


def main():
    os.environ.update(AUTH_ENABLED='true', RATE_LIMIT_ENABLED='false', PUBLIC_GATEWAY='true',
                      PUBLIC_CHAT_TRANSPORT='polling')
    allowed = []
    agent, users, store, jobs, directory = isolated_setup(loopback=allowed)
    from server import stream_runs
    from server.app import BoundedThreadingHTTPServer, RoutedRequestHandler
    from server.router import get_registry
    from server.routers.runs import register_run_routes
    stream_runs._store = store
    register_run_routes(get_registry())
    manager, tokens = seed_sessions(users + ['overflow'])
    gate = threading.Event()

    class Handler(RoutedRequestHandler):
        _auth_account_mgr = manager

        @property
        def agent(self):
            if not gate.wait(90):
                raise TimeoutError("HTTP admission gate")
            return agent

        def log_message(self, *args):
            pass

    server = BoundedThreadingHTTPServer(('127.0.0.1', 0), Handler, max_request_threads=64)
    allowed.append(server.server_address)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    barrier = threading.Barrier(len(users) + 1, timeout=40)

    def request(uid, sid=None):
        data = json.dumps({'message':'我要去南京','start_new':True, 'client_run_id':'request-'+uid})
        path = '/api/runs' if sid is None else '/api/runs/' + sid
        with closing(HTTPConnection(*server.server_address, timeout=30)) as conn:
            conn.request('POST' if sid is None else 'GET', path, data if sid is None else None,
                         {'Authorization':'Bearer '+tokens[uid], 'Content-Type':'application/json'})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read())

    def submit(i):
        uid = users[i]
        barrier.wait()
        started = time.perf_counter()
        statuses = []
        for attempt in range(5):
            if attempt:
                time.sleep(2 + (i % 31) / 40)
            try:
                code, data = request(uid)
            except (OSError, HTTPException):
                code, data = 'transport', {}
            statuses.append(str(code))
            if code not in (429, 503, 'transport'):
                break
        return uid, data.get('stream_id'), statuses, time.perf_counter()-started

    def verify(uid):
        sid = ids[uid]
        code, row = request(uid, sid)
        assert code == 200 and row['status'] == 'done' and row['stream_id'] == sid
        info = row['result']['personalization']['runtime']
        assert info['decision'] == 'ask_user' and info['steps'][-1]['action'] == 'travel.form'
        return row['result']['conversation_id'], row['finished_at'] - released

    try:
        with ThreadPoolExecutor(max_workers=len(users)) as pool:
            futures = [pool.submit(submit, i) for i in range(len(users))]
            start = time.perf_counter()
            barrier.wait()
            submitted = [future.result() for future in futures]
            admitted = time.perf_counter() - start
        ids = {u: sid for u, sid, _, _ in submitted if sid}
        summary = dict(target=len(users), accepted=len(ids), http_slots=64, workers=len(jobs._executor._threads),
                       first_http=Counter(attempts[0] for _, _, attempts, _ in submitted),
                       all_http=Counter(code for _, _, attempts, _ in submitted for code in attempts),
                       admission_ms=round(1000*admitted))
        print(json.dumps(summary), flush=True)
        assert len(ids) == len(set(ids.values())) == 200
        code, duplicate = request(users[0])
        assert code == 200 and duplicate['stream_id'] == ids[users[0]] and duplicate['reused']
        assert request('overflow')[0] == 429 and store.stats()['total_runs'] == 200
        assert request(users[1], ids[users[0]])[0] == 404
        released = time.time()
        gate.set()
        while store.stats()['active_runs'] and time.time() < released + 300:
            time.sleep(.5)
        with ThreadPoolExecutor(max_workers=8) as pool:
            verified = list(pool.map(verify, users))
        conversations = {cid for cid, _ in verified if cid}
        assert len(conversations) == 200
        p95 = sorted(dt for _, dt in verified)[math.ceil(.95*len(verified))-1]
        summary.update(unique_conversations=len(conversations), correct_wait=len(verified),
                       cross_account=404, duplicate_reused=True, overflow=429,
                       post_release_p95_ms=round(1000*p95))
        (directory/'http_metrics.json').write_text(json.dumps(summary),encoding='utf8')
        print(json.dumps(summary))
    finally:
        gate.set()
        server.shutdown()
        server.server_close()
        jobs.shutdown(wait=True)
        store.close()


if __name__ == '__main__':
    main()
