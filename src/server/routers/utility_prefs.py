"""Owner-scoped saved utility weights, in-chat quick check-in, and 6-barrier rescue APIs."""
from __future__ import annotations

from datetime import date
import sqlite3
import uuid
from urllib.parse import parse_qs, urlsplit

from server.errors import APIError
from user_profile.utility_prefs import DOMAIN_AXES, UtilityPrefError, UtilityPrefStore, PreferenceConflict

_VALID_CHECKIN_LEVELS = frozenset({"full", "partial", "none", "no_opportunity"})
_VALID_BARRIERS = frozenset({"comfort", "family", "forgot", "temporary_barrier", "unsupported", "already"})


def register_utility_prefs_routes(registry):
    def owner(handler):
        uid = (getattr(handler, "current_user", None) or {}).get("user_id")
        if not uid:
            raise APIError("UNAUTHORIZED", "请先登录再查看或保存偏好。")
        return str(uid)

    def live_state(handler, data=None):
        """Small owner-only change feed. No chat, evidence, location or client-selected IDs."""
        import json
        from contextlib import closing
        from pathlib import Path
        import paths
        from user_profile.live_sync import queue_for
        uid = owner(handler)
        try:
            path = Path(paths.USER_PROFILES_DB).resolve()
            stamp = None
            if path.is_file():
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='user_profiles'").fetchone():
                        row = db.execute("SELECT updated_at FROM user_profiles WHERE user_id=?", (uid,)).fetchone()
                        stamp = row[0] if row else None
            prefs = {}
            source = UtilityPrefStore().path.resolve()
            if source.is_file():
                with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
                    for domain, weights, changed in db.execute(
                            "SELECT domain,weights,updated_at FROM utility_prefs WHERE user_id=?", (uid,)):
                        if domain in DOMAIN_AXES:
                            from user_profile.utility_prefs import normalize
                            prefs[domain] = dict(weights=normalize(domain, json.loads(weights)), revision=changed)
            queue = queue_for(path)
            handler.send_json(dict(ok=True, profile=stamp, preferences=prefs,
                                   projecting=bool(queue and queue.pending(uid))))
        except (OSError, sqlite3.Error, ValueError, TypeError):
            raise APIError("INTERNAL", "同步状态暂不可用。", status=503) from None

    registry.add_route("GET", "/api/live-state", live_state, auth_required=True,
                       description="读取本人画像版本与最新偏好")

    def get_weights(handler, data=None):
        uid = owner(handler)
        domain = (parse_qs(urlsplit(handler.path).query).get("domain", [""])[0] or "").strip()
        if domain not in DOMAIN_AXES:
            raise APIError("BAD_REQUEST", "domain 必须是 energy 或 travel。")
        try:
            weights, revision = UtilityPrefStore().snapshot(uid, domain)
        except (OSError, sqlite3.Error):
            raise APIError("INTERNAL", "偏好暂不可用，请稍后重试。", status=503) from None
        handler.send_json({"ok": True, "domain": domain, "axes": list(DOMAIN_AXES[domain]), "weights": weights, "revision": revision})

    def put_weights(handler, data):
        uid = owner(handler)
        data = data if isinstance(data, dict) else {}
        domain = str(data.get("domain") or "").strip()
        if domain not in DOMAIN_AXES:
            raise APIError("BAD_REQUEST", "domain 必须是 energy 或 travel。")
        if data.get("reset") is True:
            try:
                UtilityPrefStore().delete(uid, domain)
            except (OSError, sqlite3.Error):
                raise APIError("INTERNAL", "偏好暂不可用，请稍后重试。", status=503) from None
            handler.send_json({"ok": True, "domain": domain, "weights": None, "reset": True})
            return
        try:
            weights, revision = UtilityPrefStore().commit(uid, domain, data.get("weights"), data.get("expected_revision", ...))
        except PreferenceConflict:
            raise APIError("CONFLICT", "其他页面已更新偏好，请核对后再保存。") from None
        except UtilityPrefError:
            raise APIError("BAD_REQUEST", "权重必须是非负数字且总和大于 0。") from None
        except (OSError, sqlite3.Error):
            raise APIError("INTERNAL", "偏好暂不可用，请稍后重试。", status=503) from None
        handler.send_json({"ok": True, "domain": domain, "axes": list(DOMAIN_AXES[domain]), "weights": weights, "revision": revision})

    def quick_checkin(handler, data):
        """Explicit voluntary check-in from chat -> updates Beta-Bernoulli difficulty ladder live."""
        uid = owner(handler)
        data = data if isinstance(data, dict) else {}
        if data.get("consent") is not True:
            raise APIError("BAD_REQUEST", "请通过主动点击确认本次自报打卡。")
        level = str(data.get("level") or "").strip().lower()
        if level not in _VALID_CHECKIN_LEVELS:
            raise APIError("BAD_REQUEST", "level 必须是 full、partial、none 或 no_opportunity。")
        behavior_key = str(data.get("behavior_key") or "home_reduce_electricity").strip()[:64] or "home_reduce_electricity"
        action_id = str(data.get("action_id") or "general_action").strip()[:64] or "general_action"
        raw_day = str(data.get("action_date") or "").strip()
        day = raw_day[:10] if len(raw_day) >= 10 else date.today().isoformat()

        from agent.behavior_closure import compute_adaptive_difficulty, load_user_behavior_events

        recorded = False
        if level != "no_opportunity":
            try:
                if "energy" in behavior_key or "electricity" in behavior_key or "water" in behavior_key:
                    from agent.energy.tracker import get_action_tracker
                    get_action_tracker().mark_completion(
                        user_id=uid,
                        plan_id=str(data.get("plan_id") or "chat-checkin")[:64],
                        action_id=action_id,
                        level=level,
                        action_date=day,
                    )
                    recorded = True
                else:
                    from user_profile.behavior_store import BehaviorStore
                    store = BehaviorStore()
                    opp_id = f"day-{day}"
                    state = store.state(uid, behavior_key, "weekly_window")
                    prev_events = [
                        e for e in (state.get("events") or [])
                        if e.get("kind") == "outcome" and e.get("opportunity_id") == opp_id
                    ]
                    superseded_ids = {e.get("supersedes") for e in (state.get("events") or []) if e.get("supersedes")}
                    active_prev = [e for e in prev_events if e.get("event_id") not in superseded_ids]
                    payload = {
                        "event_id": f"qc-{uuid.uuid4().hex[:16]}",
                        "behavior_key": behavior_key,
                        "scope": "weekly_window",
                        "kind": "outcome",
                        "value": level in ("full", "partial"),
                        "opportunity_id": opp_id,
                        "consent": True,
                        "source": "user_report",
                    }
                    if active_prev:
                        payload["supersedes"] = active_prev[-1]["event_id"]
                    store.append(uid, payload)
                    recorded = True
            except (OSError, sqlite3.Error):
                raise APIError("INTERNAL", "打卡存储暂不可用，请稍后重试。", status=503) from None
            except ValueError as exc:
                raise APIError("BAD_REQUEST", str(exc)) from None

        events = load_user_behavior_events(uid, behavior_key)
        diff = compute_adaptive_difficulty(events, behavior_key=behavior_key)
        handler.send_json({
            "ok": True,
            "recorded": recorded,
            "no_opportunity": level == "no_opportunity",
            "level": level,
            "behavior_key": behavior_key,
            "action_date": day,
            "adaptive_difficulty": diff,
            "message": (
                "已记为今日无行动机会，不会计入失败或降分。"
                if level == "no_opportunity"
                else "已记录你的自报打卡，能力阶梯后验已实时更新。"
            ),
        })

    def barrier_rescue(handler, data):
        """Canonical 6-barrier closure rescue + step-down micro-action + refreshed If-Then plan."""
        uid = owner(handler)
        data = data if isinstance(data, dict) else {}
        barrier = str(data.get("barrier") or "").strip().lower()
        if barrier not in _VALID_BARRIERS:
            raise APIError("BAD_REQUEST", "barrier 必须是 comfort/family/forgot/temporary_barrier/unsupported/already 之一。")
        action_id = str(data.get("action_id") or "").strip()[:64]
        action_title = str(data.get("action_title") or "").strip()[:120]
        behavior_key = str(data.get("behavior_key") or "home_reduce_electricity").strip()[:64]

        from agent.behavior_closure import (
            build_implementation_intention,
            compute_adaptive_difficulty,
            diagnose_barriers_and_adapt,
            load_user_behavior_events,
        )

        adaptation = diagnose_barriers_and_adapt(
            {barrier: 1},
            action_ids=[action_id] if action_id else (),
        )
        events = load_user_behavior_events(uid, behavior_key)
        diff = compute_adaptive_difficulty(
            events,
            behavior_key=behavior_key,
            recent_lapse_barrier=barrier,
        )
        intention = build_implementation_intention(action_id or "general", action_title or "当前低碳行动")
        persisted_event_id = None
        if action_id:
            try:
                from datetime import date, timedelta
                from user_profile.belief_ledger import ScopedBeliefStore
                bstore = ScopedBeliefStore()
                domain = "travel" if "travel" in behavior_key or "commute" in behavior_key else "energy"
                if barrier == "already":
                    ev = bstore.record_event(
                        user_id=uid, domain=domain, category="baseline_habit",
                        target=action_id, value=True, attribution="already_doing",
                        scope_type="standing", source="user_form",
                        evidence_span=f"barrier_rescue:{barrier}",
                    )
                else:
                    is_temp = barrier in ("temporary_barrier", "forgot", "too_busy", "weather")
                    attr_map = {
                        "forgot": "forgot",
                        "temporary_barrier": "temporary_barrier",
                        "too_busy": "temporary_barrier",
                        "weather": "temporary_barrier",
                        "family": "family_barrier",
                        "family_barrier": "family_barrier",
                        "resource_missing": "resource_missing",
                        "no_equipment": "resource_missing",
                        "standing_dislike": "standing_dislike",
                    }
                    attr = attr_map.get(barrier, "temporary_barrier" if is_temp else "comfort_barrier")
                    ev = bstore.record_event(
                        user_id=uid, domain=domain, category="scoped_constraint",
                        target=action_id, value={"exclude": True, "barrier": barrier},
                        attribution=attr,
                        scope_type="date_bounded" if is_temp else "standing",
                        valid_from=date.today().isoformat() if is_temp else None,
                        valid_until=(date.today() + timedelta(days=7)).isoformat() if is_temp else None,
                        source="user_form",
                        evidence_span=f"barrier_rescue:{barrier}",
                    )
                persisted_event_id = ev.event_id
            except Exception:
                persisted_event_id = None
        handler.send_json({
            "ok": True,
            "barrier": barrier,
            "event_id": persisted_event_id,
            "adaptation": adaptation.to_dict(),
            "adaptive_difficulty": diff,
            "if_then_plan": {
                "cue": intention.if_cue,
                "action": intention.then_action,
                "fallback": intention.fallback_action,
            },
        })

    registry.add_route("GET", "/api/utility-weights", get_weights, auth_required=True,
                       description="读取本人保存的效用权重偏好")
    registry.add_route("POST", "/api/utility-weights", put_weights, auth_required=True,
                       description="保存或重置本人的效用权重偏好")
    registry.add_route("POST", "/api/behavior/quick-checkin", quick_checkin, auth_required=True,
                       description="聊天内主动自报打卡并实时刷新Beta-Bernoulli能力阶梯")
    registry.add_route("POST", "/api/behavior/barrier-rescue", barrier_rescue, auth_required=True,
                       description="六类障碍闭环实时诊断与降幅替补微步救援")


__all__ = ["register_utility_prefs_routes"]
