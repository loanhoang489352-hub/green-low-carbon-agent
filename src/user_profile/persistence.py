"""
用户行为持久化辅助(P4-C.4)

为 GoalReminderSystem / AchievementSystem / CarbonFootprintCalculator
提供 DB 持久化能力。复用 user_profiles.db:
- user_goals
- user_achievements
- carbon_footprint_log

不破坏现有 in-memory 类行为(原 goal_tracker / achievement_system 仍可用),
只是新增"持久化"接口。
"""

from __future__ import annotations

import json
import hashlib
import math
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional


class BehaviorPersistence:
    """行为/目标/成就/碳足迹的 DB 持久化层

    4 张表(behavior_events / user_goals / user_achievements / carbon_footprint_log)
    均落在 behavior_tracker.db(由 Schema Registry 管理)
    """

    def __init__(self, db_path: str = None) -> None:
        if db_path is None:
            from paths import BEHAVIOR_TRACKER_DB

            db_path = str(BEHAVIOR_TRACKER_DB)
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        from db_schema import ensure_behavior_schema

        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            ensure_behavior_schema(conn)
        finally:
            conn.close()

    # P6.E.2: 连接池接入 — 同线程 60s 内复用连接(12.5x 性能)
    def _get_conn(self) -> sqlite3.Connection:
        from db.connection import get_connection

        return get_connection(self.db_path)

    def _release(self, conn) -> None:
        # 池化连接由 db.connection 管 TTL,这里不真关
        pass

    # ===== behavior_events =====

    def record_event(
        self,
        user_id: str,
        event_type: str,
        event_data: Dict[str, Any] = None,
        intent_type: str = None,
        context: str = None,
        carbon_impact: float = None,
        duration_minutes: int = None,
        related_interests: List[str] = None,
    ) -> int:
        """写入一条行为事件

        Args:
            user_id: 用户 ID
            event_type: 事件类型(出行/饮食/用电/低碳行为 等)
            event_data: 详细数据(JSON)
            intent_type: 关联的意图类型
            context: 上下文说明
            carbon_impact: 碳影响(kg CO2e, 正数=排放, 负数=减排)
            duration_minutes: 持续分钟
            related_interests: 关联的兴趣 ID 列表

        Returns:
            事件 ID
        """
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            now = datetime.now().isoformat()

            # P5-I.A: 落库前对 user-supplied 自由文本(event_data / context)做 PII 脱敏
            try:
                from utils.pii import mask_pii_in_dict, mask_pii

                masked_event_data = mask_pii_in_dict(event_data) if event_data else {}
                masked_context = mask_pii(context) if context else None
            except Exception as _pii_err:
                import logging

                logging.getLogger(__name__).warning(
                    "[PII] behavior_event 字段脱敏失败: %s",
                    _pii_err,
                )
                masked_event_data = event_data or {}
                masked_context = context

            cursor.execute(
                """
                INSERT INTO behavior_events
                (user_id, event_type, event_data, intent_type, context,
                 carbon_impact, duration_minutes, related_interests, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    event_type,
                    json.dumps(masked_event_data, ensure_ascii=False),
                    intent_type,
                    masked_context,
                    carbon_impact,
                    duration_minutes,
                    json.dumps(related_interests or [], ensure_ascii=False),
                    now,
                ),
            )
            event_id = cursor.lastrowid
            conn.commit()
            return event_id
        finally:
            self._release(conn)

    def get_user_events(
        self,
        user_id: str,
        event_type: str = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """查询用户行为事件"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            if event_type:
                cursor.execute(
                    """
                    SELECT id, event_type, event_data, intent_type, context,
                           carbon_impact, duration_minutes, related_interests, created_at
                    FROM behavior_events
                    WHERE user_id = ? AND event_type = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (user_id, event_type, limit),
                )
            else:
                cursor.execute(
                    """
                    SELECT id, event_type, event_data, intent_type, context,
                           carbon_impact, duration_minutes, related_interests, created_at
                    FROM behavior_events
                    WHERE user_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (user_id, limit),
                )
            rows = cursor.fetchall()
            results = []
            for row in rows:
                related = row[7]
                try:
                    related = json.loads(related) if related else []
                except (ValueError, TypeError):
                    related = []
                data = row[2]
                try:
                    data = json.loads(data) if data else {}
                except (ValueError, TypeError):
                    data = {"raw": data}
                results.append(
                    {
                        "id": row[0],
                        "event_type": row[1],
                        "event_data": data,
                        "intent_type": row[3],
                        "context": row[4],
                        "carbon_impact": row[5],
                        "duration_minutes": row[6],
                        "related_interests": related,
                        "created_at": row[8],
                    }
                )
            return results
        finally:
            self._release(conn)

    # ===== user_goals =====

    def create_goal(
        self,
        user_id: str,
        goal_type: str,
        target_value: float,
        deadline: str = None,
    ) -> int:
        """创建持久化目标"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            now = datetime.now().isoformat()
            cursor.execute(
                """
                INSERT INTO user_goals
                (user_id, goal_type, target_value, current_value, deadline,
                 status, created_at, updated_at)
                VALUES (?, ?, ?, 0, ?, 'active', ?, ?)
                """,
                (user_id, goal_type, target_value, deadline, now, now),
            )
            goal_id = cursor.lastrowid
            conn.commit()
            return goal_id
        finally:
            self._release(conn)

    def update_goal_progress(self, goal_id: int, current_value: float) -> bool:
        """更新目标进度(完成时自动标记)"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            now = datetime.now().isoformat()
            cursor.execute("SELECT target_value FROM user_goals WHERE id = ?", (goal_id,))
            row = cursor.fetchone()
            if not row:
                return False
            target = row[0]
            new_status = "completed" if current_value >= target else "active"
            cursor.execute(
                """
                UPDATE user_goals
                SET current_value = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (current_value, new_status, now, goal_id),
            )
            conn.commit()
            return True
        finally:
            self._release(conn)

    def get_active_goals(self, user_id: str) -> List[Dict[str, Any]]:
        """获取用户活跃目标"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, goal_type, target_value, current_value, deadline, status,
                       created_at, updated_at
                FROM user_goals
                WHERE user_id = ? AND status = 'active'
                ORDER BY created_at DESC
                """,
                (user_id,),
            )
            rows = cursor.fetchall()
            return [
                {
                    "id": row[0],
                    "goal_type": row[1],
                    "target_value": row[2],
                    "current_value": row[3],
                    "deadline": row[4],
                    "status": row[5],
                    "created_at": row[6],
                    "updated_at": row[7],
                }
                for row in rows
            ]
        finally:
            self._release(conn)

    # ===== user_achievements =====

    def grant_achievement(
        self,
        user_id: str,
        achievement_code: str,
        metadata: Dict[str, Any] = None,
    ) -> bool:
        """授予成就(已存在则跳过)"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            now = datetime.now().isoformat()
            # P5-I.A: 落库前脱敏
            try:
                from utils.pii import mask_pii_in_dict

                masked_meta = mask_pii_in_dict(metadata) if metadata else {}
            except Exception as _pii_err:
                import logging

                logging.getLogger(__name__).warning(
                    "[PII] achievement metadata 脱敏失败: %s",
                    _pii_err,
                )
                masked_meta = metadata or {}
            try:
                cursor.execute(
                    """
                    INSERT INTO user_achievements
                    (user_id, achievement_code, earned_at, metadata)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, achievement_code, now, json.dumps(masked_meta, ensure_ascii=False)),
                )
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                # UNIQUE 冲突:已存在
                return False
        finally:
            self._release(conn)

    def get_user_achievements(self, user_id: str) -> List[Dict[str, Any]]:
        """获取用户所有成就"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, achievement_code, earned_at, metadata
                FROM user_achievements
                WHERE user_id = ?
                ORDER BY earned_at DESC
                """,
                (user_id,),
            )
            rows = cursor.fetchall()
            results = []
            for row in rows:
                meta = row[3]
                try:
                    meta = json.loads(meta) if meta else {}
                except (ValueError, TypeError):
                    meta = {}
                results.append(
                    {
                        "id": row[0],
                        "code": row[1],
                        "earned_at": row[2],
                        "metadata": meta,
                    }
                )
            return results
        finally:
            self._release(conn)

    # ===== carbon_footprint_log =====

    def record_carbon(
        self,
        user_id: str,
        category: str,
        amount_kg_co2e: float,
        source: str = "user_report",
        metadata: Dict[str, Any] = None,
    ) -> int:
        """记录碳足迹"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            now = datetime.now().isoformat()
            # P5-I.A: 落库前脱敏
            try:
                from utils.pii import mask_pii_in_dict

                masked_meta = mask_pii_in_dict(metadata) if metadata else {}
            except Exception as _pii_err:
                import logging

                logging.getLogger(__name__).warning(
                    "[PII] carbon metadata 脱敏失败: %s",
                    _pii_err,
                )
                masked_meta = metadata or {}
            cursor.execute(
                """
                INSERT INTO carbon_footprint_log
                (user_id, category, amount_kg_co2e, recorded_at, source, metadata)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    category,
                    amount_kg_co2e,
                    now,
                    source,
                    json.dumps(masked_meta, ensure_ascii=False),
                ),
            )
            log_id = cursor.lastrowid
            conn.commit()
            return log_id
        finally:
            self._release(conn)

    @staticmethod
    def _masked(data: Dict[str, Any]) -> Dict[str, Any]:
        from utils.pii import mask_pii_in_dict

        return mask_pii_in_dict(data)

    def record_carbon_quantification(
        self,
        user_id: str,
        event_id: str,
        category: str,
        activity_amount: Optional[float],
        activity_unit: str,
        result: Dict[str, Any],
        source: str = "user_report",
    ) -> Dict[str, Any]:
        """Atomically persist one activity and its typed calculation, once per user/event.

        Unknown emissions stay NULL. A retry with changed input is a conflict, not
        an amendment or another reward. Legacy logs stay in their original table.
        """
        if not user_id or not isinstance(event_id, str) or not event_id.strip():
            raise ValueError("user_id and a stable event_id are required")
        if not isinstance(result, dict):
            raise ValueError("quantification result must be a dictionary")
        if activity_amount is not None:
            if isinstance(activity_amount, bool) or not math.isfinite(float(activity_amount)) or float(activity_amount) < 0:
                raise ValueError("activity_amount must be a finite nonnegative number")
            activity_amount = float(activity_amount)
        gas = result.get("gas") or "unknown"
        status = result.get("status", "unquantified")
        evidence_level = result.get("evidence_level", "self_reported")
        if gas not in {"CO2", "CO2e", "unknown"}:
            raise ValueError("Unsupported greenhouse gas unit")
        if status not in {"estimated", "unquantified"}:
            raise ValueError("Only estimated or unquantified results can be recorded")
        if evidence_level not in {"self_reported", "planned"}:
            raise ValueError("Unsupported activity evidence level")
        amounts = []
        for key, kind in (("actual_emission_kg", "actual_emission"), ("avoided_emission_kg", "avoided_emission")):
            amount = result.get(key)
            if amount is None:
                continue
            if isinstance(amount, bool) or not math.isfinite(float(amount)):
                raise ValueError("Emission amounts must be finite or unknown")
            amount = float(amount)
            if kind == "actual_emission" and amount < 0:
                raise ValueError("Actual emissions cannot be negative")
            if gas == "unknown" or status == "unquantified":
                raise ValueError("A quantified amount requires a gas and estimation status")
            amounts.append((kind, amount))
        if not amounts:
            amounts = [("unquantified", None)]
        result_unit = result.get("unit")
        if result_unit not in (None, "kg", "kgCO2", "kgCO2e"):
            raise ValueError("Ledger quantity unit must be kg")
        if result_unit in {"kgCO2", "kgCO2e"} and gas != result_unit[2:]:
            raise ValueError("Ledger unit and gas must agree")
        payload = {
            "category": category, "activity_amount": activity_amount,
            "activity_unit": activity_unit, "source": source, "quantification": result,
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        stored_payload = self._masked(payload)
        metadata = json.dumps(stored_payload, ensure_ascii=False, allow_nan=False)
        factor = result.get("factor") or {}
        factor_year = factor.get("year", factor.get("data_year", factor.get("reporting_year"))) if isinstance(factor, dict) else None
        methodology = result.get("methodology")
        if isinstance(methodology, (dict, list)):
            methodology = json.dumps(methodology, ensure_ascii=False)
        conn = self._get_conn()
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                previous = conn.execute(
                    "SELECT id,payload_hash,event_data FROM behavior_events WHERE user_id=? AND stable_event_id=?",
                    (user_id, event_id),
                ).fetchone()
                if previous:
                    if previous[1] != digest:
                        raise ValueError("event_id already exists with a different activity or calculation")
                    ids = [row[0] for row in conn.execute(
                        "SELECT id FROM carbon_quantifications WHERE user_id=? AND stable_event_id=? ORDER BY id",
                        (user_id, event_id),
                    )]
                    return {
                        "event_id": event_id, "behavior_event_id": previous[0], "log_ids": ids,
                        "created": False, "result": json.loads(previous[2])["quantification"],
                    }
                now = datetime.now().isoformat()
                cursor = conn.execute(
                    "INSERT INTO behavior_events (user_id,event_type,event_data,created_at,stable_event_id,payload_hash) "
                    "VALUES (?,?,?,?,?,?)",
                    (user_id, category, metadata, now, event_id, digest),
                )
                behavior_event_id = cursor.lastrowid
                ids = []
                for kind, amount in amounts:
                    cursor = conn.execute(
                        "INSERT INTO carbon_quantifications "
                        "(user_id,stable_event_id,category,record_kind,amount_kg,gas,unit,status,evidence_level,"
                        "boundary,methodology,factor_year,activity_amount,activity_unit,recorded_at,source,metadata) "
                        "VALUES (?,?,?,?,?,?,'kg',?,?,?,?,?,?,?,?,?,?)",
                        (user_id, event_id, category, kind, amount, gas, status, evidence_level,
                         result.get("boundary"), methodology, factor_year, activity_amount, activity_unit,
                         now, source, metadata),
                    )
                    ids.append(cursor.lastrowid)
                return {
                    "event_id": event_id, "behavior_event_id": behavior_event_id,
                    "log_ids": ids, "created": True, "result": stored_payload["quantification"],
                }
        finally:
            self._release(conn)

    def get_carbon_report(self, user_id: str, days: int = 30, *, category: str = None) -> Dict[str, Any]:
        """User-scoped estimates by kind/gas; no guessed totals or automatic netting."""
        from datetime import timedelta

        if not user_id:
            raise ValueError("user_id is required for a carbon report")
        if isinstance(days, bool) or not isinstance(days, int) or days < 1:
            raise ValueError("days must be a positive integer")
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        query_filter = "user_id=? AND recorded_at>=?"
        query_parameters = [user_id, cutoff]
        if category and category != "all":
            query_filter += " AND category=?"
            query_parameters.append(category)
        conn = self._get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM carbon_quantifications WHERE {query_filter} ORDER BY recorded_at,id",
                query_parameters,
            ).fetchall()
            legacy = conn.execute(
                f"SELECT * FROM carbon_footprint_log WHERE {query_filter} ORDER BY recorded_at,id",
                query_parameters,
            ).fetchall()
            actual = {"CO2": None, "CO2e": None}
            avoided = {"CO2": None, "CO2e": None}
            planned = {"actual_emission": {"CO2": None, "CO2e": None}, "avoided_emission": {"CO2": None, "CO2e": None}}
            breakdown = {}
            boundary_breakdown = {}
            planned_boundary_breakdown = {}
            scoped_totals = {}
            planned_scoped_totals = {}
            category_scoped_totals = {}
            entries = []
            for row in rows:
                entry = dict(row)
                entry["metadata"] = json.loads(entry["metadata"] or "{}")
                entry["ledger_source"] = "carbon_quantifications"
                entries.append(entry)
                kind, gas, amount = entry["record_kind"], entry["gas"], entry["amount_kg"]
                if kind not in {"actual_emission", "avoided_emission"} or gas not in actual or amount is None:
                    continue
                boundary = entry["boundary"] or "unspecified"
                if entry["evidence_level"] == "planned":
                    boundaries = planned_boundary_breakdown
                    groups = planned_scoped_totals
                else:
                    boundaries = boundary_breakdown
                    groups = scoped_totals
                    category_group = category_scoped_totals.setdefault((entry["category"], kind, gas), {})
                    category_group[boundary] = category_group.get(boundary, 0) + amount
                scope = boundaries.setdefault(boundary, {}).setdefault(kind, {"CO2": None, "CO2e": None})
                scope[gas] = (scope[gas] or 0) + amount
                group = groups.setdefault((kind, gas), {})
                group[boundary] = group.get(boundary, 0) + amount
            mixed_boundaries = {}
            planned_mixed_boundaries = {}
            category_mixed_boundaries = {}
            for groups, targets, mixed in (
                (scoped_totals, {"actual_emission": actual, "avoided_emission": avoided}, mixed_boundaries),
                (planned_scoped_totals, planned, planned_mixed_boundaries),
            ):
                for (kind, gas), values in groups.items():
                    if len(values) == 1:
                        targets[kind][gas] = next(iter(values.values()))
                    else:
                        mixed.setdefault(kind, {})[gas] = sorted(values)
            for (entry_category, kind, gas), values in category_scoped_totals.items():
                scope = breakdown.setdefault(entry_category, {}).setdefault(kind, {"CO2": None, "CO2e": None})
                if len(values) == 1:
                    scope[gas] = next(iter(values.values()))
                else:
                    category_mixed_boundaries.setdefault(entry_category, {}).setdefault(kind, {})[gas] = sorted(values)
            legacy_records = []
            for row in legacy:
                entry = dict(row)
                entry.update(record_kind="legacy_unclassified", gas="unknown", status="legacy_unclassified",
                             evidence_level="legacy_unclassified", ledger_source="carbon_footprint_log")
                try:
                    entry["metadata"] = json.loads(entry["metadata"] or "{}")
                except (ValueError, TypeError):
                    entry["metadata"] = {"raw": entry["metadata"]}
                legacy_records.append(entry)
            return {
                "user_id": user_id, "days": days, "period": f"近{days}天", "category": category or "all", "unit": "kg",
                "actual_emission_kg": actual, "avoided_emission_kg": avoided,
                "planned_emission_kg": planned, "category_breakdown": breakdown,
                "boundary_breakdown": boundary_breakdown,
                "planned_boundary_breakdown": planned_boundary_breakdown,
                "mixed_boundaries": mixed_boundaries, "planned_mixed_boundaries": planned_mixed_boundaries,
                "category_mixed_boundaries": category_mixed_boundaries,
                "unquantified_count": sum(e["record_kind"] == "unquantified" for e in entries),
                "legacy_count": len(legacy_records), "legacy_records": legacy_records,
                "entries": entries, "status": "estimated" if boundary_breakdown else "unquantified",
                "notes": ["按气体与核算边界分别汇总；多边界主合计留空并列明mixed_boundaries；缺值不表示零。", "减排估算不自动抵销实际排放；历史记录单列，计划量不计入已记录行为汇总。"],
            }
        finally:
            self._release(conn)

    def calculate_weekly_total(self, user_id: str) -> Optional[float]:
        """Known estimated actual CO2e only; legacy or missing data returns None."""
        return self.get_carbon_report(user_id, days=7)["actual_emission_kg"]["CO2e"]


# 单例
_persistence: Optional[BehaviorPersistence] = None


def get_behavior_persistence() -> BehaviorPersistence:
    """获取持久化单例"""
    global _persistence
    if _persistence is None:
        _persistence = BehaviorPersistence()
    return _persistence
