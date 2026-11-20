"""Owner-scoped Wiki corrections. Files propose facts; only user confirmation applies.

The authoritative profile and its graph change in one immediate transaction.
No model output, arbitrary Markdown, path, user identifier or permission is mined.
"""
from __future__ import annotations

from copy import deepcopy
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import sqlite3
import uuid

_log = logging.getLogger(__name__)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
MAX_CHANGES = 20
_LABELS = {
    "basic.region": "常住城市或区县", "basic.age_group": "年龄段", "basic.family_type": "家庭构成",
    "travel.commute_mode": "通勤方式", "travel.commute_distance_km": "单程通勤距离（公里）",
    "diet_consumption.dietary_preference": "饮食选择", "diet_consumption.purchase_preference": "消费选择",
    "preferences.response_length": "回答长度", "preferences.content_depth": "内容深度",
    "preferences.tone": "回答语气", "preferences.format_preference": "回答格式",
    "preferences.primary_interests": "关注领域", "preferences.behavior_stage": "行动阶段",
    "home_energy.family_size": "家庭人数", "home_energy.home_size_sqm": "住房面积（平方米）",
    "home_energy.city": "家庭所在城市", "home_energy.appliances": "正在使用的电器",
    "home_energy.uses_gas": "是否使用燃气", "home_energy.monthly_electricity_bill": "每月电费（元）",
    "home_energy.monthly_water_bill": "每月水费（元）", "home_energy.monthly_gas_bill": "每月燃气费（元）",
    "home_energy.peak_offpeak_usage": "峰谷用电习惯", "home_energy.ac_temp_setting": "空调温度（℃）",
    "home_energy.has_incandescent": "是否有白炽灯", "home_energy.has_drip": "是否存在滴漏",
    "home_energy.priority": "行动优先目标", "home_energy.already_doing": "已在做的家庭行动",
    "home_energy.excluded_actions": "不接受的家庭行动", "home_energy.shower_minutes": "每次淋浴时间（分钟）",
    "home_energy.shower_flow_lpm": "花洒流量（升/分钟）", "home_energy.showers_per_person_week": "每人每周淋浴次数",
    "home_energy.water_price_per_m3": "当地水价（元/立方米）",
}


class WikiEditError(ValueError):
    def __init__(self, code, message, **details):
        self.code, self.details = code, details
        super().__init__(message)


# Public names intentionally map to a fixed internal field, never a caller path.
_SPECS = {
    "basic.region": ("basic_info", "region", "text", 2, 60),
    "basic.age_group": ("basic_info", "age_group", "enum", ["18-25", "26-35", "36-45", "46-55", "56+"], None),
    "basic.family_type": ("basic_info", "family_type", "enum", ["1", "2", "3", "4", "3-4", "5+"], None),
    "travel.commute_mode": ("behavior_profile.travel_habits", "commute_mode", "enum", ["subway", "bus", "bike", "walk", "drive", "mixed", "none"], None),
    "travel.commute_distance_km": ("behavior_profile.travel_habits", "commute_distance_km", "number", 0, 200),
    "diet_consumption.dietary_preference": ("behavior_profile.diet_habits", "dietary_preference", "enum", ["vegetarian", "vegan", "omnivore", "flexitarian"], None),
    "diet_consumption.purchase_preference": ("behavior_profile.consumption_habits", "purchase_preference", "enum", ["secondhand", "durable", "repair", "new", "local"], None),
    "preferences.response_length": ("preferences", "response_length", "enum", ["short", "medium", "long"], None),
    "preferences.content_depth": ("preferences", "content_depth", "enum", ["simple", "balanced", "detailed"], None),
    "preferences.tone": ("preferences", "tone", "enum", ["encouraging", "friendly", "professional", "gentle", "analytical"], None),
    "preferences.format_preference": ("preferences", "format_preference", "enum", ["text", "list", "table"], None),
    "preferences.primary_interests": ("eco_profile", "primary_interests", "interests", 0, 8),
    "preferences.behavior_stage": ("eco_profile", "behavior_stage", "enum", ["无意向", "意向", "准备", "行动", "维持"], None),
}
_ENERGY_SPECS = {
    "city": ("text", 2, 60), "family_size": ("integer", 1, 20),
    "home_size_sqm": ("number", 10, 2000), "appliances": ("list", 0, 20),
    "uses_gas": ("boolean", None, None),
    "monthly_electricity_bill": ("number", 0, 5000),
    "monthly_water_bill": ("number", 0, 1000),
    "monthly_gas_bill": ("number", 0, 5000),
    "peak_offpeak_usage": ("enum", ["peak", "offpeak", "mixed"], None),
    "ac_temp_setting": ("integer", 16, 32),
    "has_incandescent": ("boolean", None, None), "has_drip": ("boolean", None, None),
    "priority": ("enum", ["easy", "money", "eco", "comfort"], None),
    "already_doing": ("actions", 0, 30), "excluded_actions": ("actions", 0, 30),
    "shower_minutes": ("positive", 0, 120), "shower_flow_lpm": ("positive", 0, 50),
    "showers_per_person_week": ("number", 0, 21),
    "water_price_per_m3": ("positive", 0, 100),
}
for _key, _spec in _ENERGY_SPECS.items():
    _SPECS["home_energy." + _key] = ("behavior_profile.home_energy_usage", _key, *_spec)


def editable_fields(profile=None):
    """Fixed schema for the UI; neither server paths nor account data are exposed."""
    fields = []
    for name, (_, _, kind, lower, upper) in _SPECS.items():
        public_type = ("number" if kind in ("number", "integer", "positive") else
                       "array" if kind in ("list", "actions", "interests") else
                       "boolean" if kind == "boolean" else "string")
        item = {"name": name, "field": name, "label": _LABELS.get(name, name),
                "type": public_type, "validation_type": kind, "nullable": True}
        if kind == "enum":
            item["options"] = lower
        elif kind not in ("boolean",):
            item.update({"min": lower, "max": upper})
        if profile is not None:
            item["current_value"] = _read_field(profile, name)
        fields.append(item)
    return fields


def _clean_text(value, lower, upper):
    if not isinstance(value, str) or not lower <= len(value.strip()) <= upper:
        raise WikiEditError("VALIDATION", "文本长度不符合字段要求")
    value = value.strip()
    if any(ord(char) < 32 for char in value):
        raise WikiEditError("VALIDATION", "字段不允许控制字符")
    return value


def validate_changes(changes):
    if not isinstance(changes, dict) or not 1 <= len(changes) <= MAX_CHANGES:
        raise WikiEditError("VALIDATION", "更正应包含1至20个允许字段")
    normalized = {}
    for field, value in changes.items():
        if field not in _SPECS:
            raise WikiEditError("VALIDATION", "包含不允许更改的画像字段")
        if value is None:
            normalized[field] = None
            continue
        _, _, kind, lower, upper = _SPECS[field]
        if kind in ("number", "positive", "integer"):
            try:
                valid = (isinstance(value, (int, float)) and not isinstance(value, bool)
                         and math.isfinite(value) and lower <= value <= upper)
            except (OverflowError, TypeError, ValueError):
                valid = False
            if kind == "positive":
                valid = valid and value > lower
            if kind == "integer":
                valid = valid and isinstance(value, int)
            if not valid:
                raise WikiEditError("VALIDATION", "数值超出字段允许范围", field=field)
        elif kind == "boolean":
            if not isinstance(value, bool):
                raise WikiEditError("VALIDATION", "此字段需要是或否", field=field)
        elif kind == "enum":
            if not isinstance(value, str) or value not in lower:
                raise WikiEditError("VALIDATION", "枚举选项无效", field=field)
        elif kind == "text":
            value = _clean_text(value, lower, upper)
        elif kind in ("list", "actions", "interests"):
            if not isinstance(value, list) or len(value) > upper:
                raise WikiEditError("VALIDATION", "列表过长或类型无效", field=field)
            value = [_clean_text(item, 1, 60) for item in value]
            if kind == "actions" and any(not re.fullmatch(r"[a-z][a-z0-9_]{0,59}", item) for item in value):
                raise WikiEditError("VALIDATION", "行动标识无效", field=field)
            if kind == "interests":
                from user_profile.user_profile import UserProfileManager
                allowed = {item["id"] for item in UserProfileManager.ECO_INTERESTS}
                if set(value) - allowed:
                    raise WikiEditError("VALIDATION", "关注领域无效", field=field)
            value = list(dict.fromkeys(value))
        normalized[field] = value
    if "home_energy.city" in normalized and "basic.region" in normalized:
        if normalized["home_energy.city"] != normalized["basic.region"]:
            raise WikiEditError("VALIDATION", "家庭城市与常住地区的更正相互冲突")
    if "home_energy.family_size" in normalized and "basic.family_type" in normalized:
        value = normalized["home_energy.family_size"]
        expected = None if value is None else str(value) if value < 5 else "5+"
        if normalized["basic.family_type"] != expected:
            raise WikiEditError("VALIDATION", "家庭人数与家庭构成的更正相互冲突")
    return normalized


def _section(profile, path):
    current = profile
    for key in path.split("."):
        if not isinstance(current.get(key), dict):
            current[key] = {}
        current = current[key]
    return current


def _read_field(profile, name):
    path, key, *_ = _SPECS[name]
    current = profile
    for part in path.split("."):
        current = current.get(part, {}) if isinstance(current, dict) else {}
    return deepcopy(current.get(key)) if isinstance(current, dict) else None


def _apply_changes(profile, changes, proposal_id):
    profile = deepcopy(profile)
    now = datetime.now(timezone.utc).isoformat()
    coupled = dict(changes)
    if "home_energy.family_size" in changes:
        value = changes["home_energy.family_size"]
        coupled["basic.family_type"] = None if value is None else str(value) if value < 5 else "5+"
    elif "basic.family_type" in changes:
        value = changes["basic.family_type"]
        coupled["home_energy.family_size"] = int(value) if value in ("1", "2", "3", "4") else None
    if "home_energy.city" in changes:
        coupled["basic.region"] = changes["home_energy.city"]
    elif "basic.region" in changes:
        coupled["home_energy.city"] = changes["basic.region"]
    for name, value in coupled.items():
        path, field, *_ = _SPECS[name]
        section = _section(profile, path)
        # Explicit None stays present: household snapshots must not refill it.
        section[field] = deepcopy(value)
        section.setdefault("_evidence", {})[field] = {
            "source": "user_form", "origin": "wiki_manual", "proposal_id": proposal_id,
            "status": "confirmed", "confidence": 1.0, "value": deepcopy(value),
            "confirmed_at": now,
        }
        if path == "behavior_profile.home_energy_usage":
            intake = section.setdefault("_intake", {})
            if value is None:
                intake.pop(field, None)
            else:
                intake[field] = {"status": "answered", "updated_at": now}
    # The legacy energy graph can retain demographic nodes omitted by projection.
    # Remove cleared nodes before the projection rebuilds current facts.
    if isinstance(profile.get("graph"), dict):
        cleared = {_SPECS[name][1] for name, value in coupled.items() if value is None}
        graph = profile["graph"]
        obsolete = {node.get("node_id") for node in graph.get("nodes", [])
                    if node.get("node_type") in ("household_fact", "demographic_fact")
                    and (node.get("properties") or {}).get("field") in cleared}
        graph["nodes"] = [node for node in graph.get("nodes", []) if node.get("node_id") not in obsolete]
        graph["edges"] = [edge for edge in graph.get("edges", [])
                          if edge.get("source") not in obsolete and edge.get("target") not in obsolete]
    if "preferences.primary_interests" in changes:
        value = changes["preferences.primary_interests"]
        learning = _section(profile, "preference_learning")
        learning["confirmed_interests"] = deepcopy(value) if value is not None else []
        learning["rejected_topics"] = [item for item in learning.get("rejected_topics", []) if item not in (value or [])]
    if changes.get("home_energy.uses_gas") is False:
        usage = _section(profile, "behavior_profile.home_energy_usage")
        if isinstance(usage.get("appliances"), list):
            usage["appliances"] = [item for item in usage["appliances"] if "燃气" not in item and not item.startswith("gas_")]
            if "appliances" in (usage.get("_evidence") or {}):
                usage["_evidence"]["appliances"]["value"] = deepcopy(usage["appliances"])
    profile["updated_at"] = now
    return profile, coupled


class WikiEditService:
    def __init__(self, store):
        self.store = store
        self.db_path = Path(store.index_db_path)
        self.profiles_db = Path(store.profiles_db)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS wiki_proposals (
                id TEXT PRIMARY KEY, user_id TEXT NOT NULL, content_hash TEXT NOT NULL,
                base_revision TEXT NOT NULL, changes_json TEXT NOT NULL,
                old_values_json TEXT NOT NULL, origin TEXT NOT NULL, status TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                applied_revision TEXT, UNIQUE(user_id,content_hash))""")

    @contextmanager
    def _connect(self):
        if self.db_path.resolve() != self.db_path.absolute():
            raise WikiEditError("DEPENDENCY_DOWN", "Wiki索引位置无效")
        conn = sqlite3.connect(str(self.db_path), timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _profile(self, user_id):
        if not self.profiles_db.exists():
            raise WikiEditError("DEPENDENCY_DOWN", "画像数据库暂不可用")
        with closing(sqlite3.connect(self.profiles_db.as_uri() + "?mode=ro", uri=True)) as conn:
            row = conn.execute("SELECT profile_data FROM user_profiles WHERE user_id=?", (user_id,)).fetchone()
        if row is None:
            raise WikiEditError("NOT_FOUND", "本人画像不存在")
        return json.loads(row[0])

    @staticmethod
    def _public(row):
        result = dict(row)
        result["changes"] = json.loads(result.pop("changes_json"))
        result["old_values"] = json.loads(result.pop("old_values_json"))
        result["before"] = deepcopy(result["old_values"])
        result.pop("user_id", None)
        return result

    def create(self, user_id, base_revision, changes, *, origin="web"):
        if not isinstance(base_revision, str) or not _HEX64.fullmatch(base_revision):
            raise WikiEditError("VALIDATION", "请提供当前画像修订号")
        changes = validate_changes(changes)
        encoded = json.dumps({"base_revision": base_revision, "changes": changes},
                             ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        fingerprint = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self.store.user_lock(user_id), self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM wiki_proposals WHERE user_id=? AND content_hash=?", (user_id, fingerprint)).fetchone()
            if row:
                return self._public(row), False
            count = conn.execute("SELECT count(*) FROM wiki_proposals WHERE user_id=? AND status='pending'", (user_id,)).fetchone()[0]
            if count >= 25:
                raise WikiEditError("CONFLICT", "待审更正已达25条，请先处理已有建议")
            profile = self._profile(user_id)
            old = {name: _read_field(profile, name) for name in changes}
            now = datetime.now(timezone.utc).isoformat()
            proposal_id = uuid.uuid4().hex
            conn.execute("INSERT INTO wiki_proposals VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
                         (proposal_id, user_id, fingerprint, base_revision,
                          json.dumps(changes, ensure_ascii=False, allow_nan=False),
                          json.dumps(old, ensure_ascii=False), origin, "pending", now, now))
            return self._public(conn.execute("SELECT * FROM wiki_proposals WHERE id=?", (proposal_id,)).fetchone()), True

    def list(self, user_id, limit=50):
        with self._connect() as conn:
            return [self._public(row) for row in conn.execute(
                "SELECT * FROM wiki_proposals WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
                (user_id, min(max(int(limit), 1), 100)))]

    def get(self, user_id, proposal_id):
        with self._connect() as conn:
            return self._public(self._get(conn, user_id, proposal_id))

    def _get(self, conn, user_id, proposal_id, *, prefix=""):
        if not isinstance(proposal_id, str) or not _HEX32.fullmatch(proposal_id):
            raise WikiEditError("VALIDATION", "更正标识无效")
        row = conn.execute(f"SELECT * FROM {prefix}wiki_proposals WHERE id=? AND user_id=?", (proposal_id, user_id)).fetchone()
        if row is None:
            raise WikiEditError("NOT_FOUND", "更正建议不存在")
        return row

    def reject(self, user_id, proposal_id):
        with self.store.user_lock(user_id), self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._get(conn, user_id, proposal_id)
            if row["status"] not in ("pending", "rejected", "conflict"):
                raise WikiEditError("CONFLICT", "已应用的更正不能拒绝")
            conn.execute("UPDATE wiki_proposals SET status='rejected',updated_at=? WHERE id=? AND user_id=?",
                         (datetime.now(timezone.utc).isoformat(), proposal_id, user_id))
            return {"id": proposal_id, "status": "rejected"}

    def apply(self, user_id, proposal_id, *, profile_manager=None):
        from user_profile.wiki_store import profile_revision
        from user_profile.graph_store import SQLiteGraphStore
        with self.store.user_lock(user_id):
            if not self.profiles_db.exists() or self.db_path.resolve() != self.db_path.absolute():
                raise WikiEditError("DEPENDENCY_DOWN", "画像或Wiki索引暂不可用")
            conn = sqlite3.connect(str(self.profiles_db), timeout=5)
            conn.row_factory = sqlite3.Row
            conflict_revision = None
            try:
                conn.execute("PRAGMA busy_timeout=5000")
                conn.execute("ATTACH DATABASE ? AS wiki", (str(self.db_path),))
                conn.execute("BEGIN IMMEDIATE")
                row = self._get(conn, user_id, proposal_id, prefix="wiki.")
                if row["status"] == "applied":
                    return {"id": proposal_id, "status": "applied", "profile_revision": row["applied_revision"], "already_applied": True}
                if row["status"] != "pending":
                    raise WikiEditError("CONFLICT", "更正建议已被处理")
                current_row = conn.execute("SELECT profile_data FROM user_profiles WHERE user_id=?", (user_id,)).fetchone()
                if not current_row:
                    raise WikiEditError("NOT_FOUND", "本人画像不存在")
                profile = json.loads(current_row[0])
                revision = profile_revision(profile)
                if revision != row["base_revision"]:
                    conn.execute("UPDATE wiki.wiki_proposals SET status='conflict',updated_at=? WHERE id=? AND user_id=?",
                                 (datetime.now(timezone.utc).isoformat(), proposal_id, user_id))
                    conn.commit()
                    conflict_revision = revision
                else:
                    changes = validate_changes(json.loads(row["changes_json"]))
                    profile, coupled = _apply_changes(profile, changes, proposal_id)
                    profile["graph"] = SQLiteGraphStore(conn).sync(user_id, profile)
                    revision = profile_revision(profile)
                    conn.execute("UPDATE user_profiles SET profile_data=?,updated_at=? WHERE user_id=?",
                                 (json.dumps(profile, ensure_ascii=False, allow_nan=False), profile["updated_at"], user_id))
                    conn.execute("UPDATE wiki.wiki_proposals SET status='applied',applied_revision=?,updated_at=? WHERE id=? AND user_id=?",
                                 (revision, profile["updated_at"], proposal_id, user_id))
                    conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()
            if conflict_revision:
                raise WikiEditError("CONFLICT", "画像已发生变化，请基于最新资料重新提交更正", current_revision=conflict_revision)
            if profile_manager is not None:
                profile_manager._profile_cache.pop(user_id, None)
            warnings = []
            try:
                self._refresh_household(user_id, profile, coupled)
            except Exception as error:
                warnings.append("家庭快照刷新待重试；主画像更正已保存")
                _log.warning("wiki household refresh failed (%s)", type(error).__name__)
            try:
                synced = self.store.sync_user(user_id, profile=profile)
                if synced.get("error") or synced.get("ok") is False:
                    warnings.append("Wiki投影待重试；主画像更正已保存")
            except Exception as error:
                warnings.append("Wiki投影待重试；主画像更正已保存")
                _log.warning("wiki projection refresh failed (%s)", type(error).__name__)
            return {"id": proposal_id, "status": "applied", "profile_revision": revision, "warnings": warnings}

    def _refresh_household(self, user_id, profile, changes):
        """Discard cleared snapshot answers before resolving canonical facts."""
        db_path = Path(getattr(self.store, "households_db", self.profiles_db.parent / "households.db"))
        if not db_path.exists():
            return
        from agent.energy.models import HouseholdProfile
        from agent.energy.personalization import resolve_profile
        with closing(sqlite3.connect(str(db_path), timeout=5)) as conn, conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='household_profiles'").fetchone():
                return
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT profile_json,delegation_level FROM household_profiles WHERE user_id=?", (user_id,)).fetchone()
            raw = json.loads(row[0]) if row else {"user_id": user_id}
            changed = {name.partition(".")[2]: value for name, value in changes.items() if name.startswith("home_energy.")}
            for field, value in changed.items():
                raw[field] = deepcopy(value)
                raw["declined_intake_fields"] = [item for item in raw.get("declined_intake_fields", []) if item != field]
                if value is None:
                    (raw.get("intake_answers") or {}).pop(field, None)
                    raw["confirmed_fields"] = [item for item in raw.get("confirmed_fields", []) if item != field]
                elif field not in raw.setdefault("confirmed_fields", []):
                    raw["confirmed_fields"].append(field)
            raw["intake_pending"] = False
            refreshed, _ = resolve_profile(user_id, profile, HouseholdProfile.from_dict(raw))
            for field in ("appliances", "already_doing", "excluded_actions"):
                if getattr(refreshed, field) is None:
                    setattr(refreshed, field, [])
            now = datetime.now(timezone.utc).isoformat()
            refreshed.updated_at = now
            conn.execute("""INSERT INTO household_profiles(user_id,profile_json,delegation_level,updated_at)
                VALUES (?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET profile_json=excluded.profile_json,
                delegation_level=excluded.delegation_level,updated_at=excluded.updated_at""",
                         (user_id, json.dumps(refreshed.to_dict(), ensure_ascii=False), int(refreshed.delegation_level), now))


def scan_user(store, user_id):
    """One fixed JSON block becomes a pending proposal; scanning never applies it."""
    with store.user_lock(user_id):
        page = store.read_page(user_id, "manual.corrections")
        content = page.get("content", "") if page else ""
        if not content.strip():
            return {"created": 0, "issues": []}
        if len(content) > 16000:
            return {"created": 0, "issues": ["人工更正页过长"]}
        blocks = re.findall(r"^```json\s*\n([\s\S]*?)^```\s*$", content, re.MULTILINE)
        # The template deliberately contains no executable block.
        if not blocks:
            return {"created": 0, "issues": [] if "```" not in content else ["更正需要一个固定json代码块"]}
        if len(blocks) != 1:
            return {"created": 0, "issues": ["人工更正页仅允许一个json代码块"]}
        try:
            payload = json.loads(blocks[0])
            if not isinstance(payload, dict) or set(payload) != {"base_revision", "changes"}:
                raise WikiEditError("VALIDATION", "更正块只允许base_revision和changes")
            if (payload["changes"] == {} and isinstance(payload["base_revision"], str)
                    and _HEX64.fullmatch(payload["base_revision"])):
                return {"created": 0, "issues": []}
            proposal, created = WikiEditService(store).create(user_id, payload["base_revision"], payload["changes"], origin="obsidian_manual")
            return {"created": int(created), "proposal_id": proposal["id"], "status": proposal["status"], "issues": []}
        except (ValueError, TypeError) as error:
            message = str(error) if isinstance(error, WikiEditError) else "人工更正JSON格式无效"
            return {"created": 0, "issues": [message]}
