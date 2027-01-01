"""Private, per-account Markdown Wiki derived from canonical profile facts.

Profiles are read-only here. Manual pages are never generated over, and model
summaries have their own provenance and revision instead of becoming facts.
"""
from __future__ import annotations

from contextlib import contextmanager, closing
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import html
import json
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading
import time
import uuid

from paths import DATA_DIR, USER_PROFILES_DB

log = logging.getLogger(__name__)
CONFIG_PATH = DATA_DIR / "profile_wiki_config.json"
DOMAINS = ("basic", "travel", "home_energy", "diet_consumption", "preferences")
DOMAIN_TITLES = {"basic": "基础与家庭", "travel": "日常出行", "home_energy": "家庭能源",
                 "diet_consumption": "饮食与消费", "preferences": "兴趣与回答偏好"}
MAX_NOTE_CHARS = 10000
MAX_PAGE_BYTES = 250000
_locks_guard = threading.Lock()
_locks: dict[tuple[str, str], threading.RLock] = {}
_singleton_lock = threading.Lock()
_singleton: tuple[str, "WikiStore"] | None = None

# Fixed, public page IDs map to private, server-selected paths. No caller paths.
PAGE_PATHS = {"index": "index.md", "evidence": "evidence.md", "history": "history.md",
              "local.green_context": "local_green.md",
              "manual.notes": "manual/notes.md", "manual.corrections": "manual/corrections.md",
              **{"domain." + domain: "domains/" + domain + ".md" for domain in DOMAINS},
              **{"summary." + domain: "reflections/" + domain + ".md" for domain in DOMAINS}}

_FIELD_GROUPS = {
    "basic": (("basic_info", ("region", "age_group", "gender", "income_level", "family_type",
                              "occupation", "education")),),
    "travel": (("behavior_profile.travel_habits", ("preferred_mode", "preferred_modes", "transport_mode",
                  "commute_mode", "commute_distance_km", "max_duration_min", "max_cycling_minutes",
                  "max_walking_minutes", "rain_preference", "budget", "frequency")),),
    "home_energy": (("behavior_profile.home_energy_usage", ("city", "family_size", "home_size_sqm",
                  "appliances", "uses_gas", "monthly_electricity_bill", "monthly_water_bill",
                  "monthly_gas_bill", "peak_offpeak_usage", "ac_temp_setting", "has_incandescent",
                  "has_drip", "priority", "already_doing", "excluded_actions", "shower_minutes",
                  "shower_flow_lpm", "showers_per_person_week", "water_price_per_m3")),),
    "diet_consumption": (("behavior_profile.diet_habits", ("dietary_preference", "food_waste",
                          "local_food_preference")), ("behavior_profile.consumption_habits",
                          ("purchase_preference", "reuse_preference", "packaging_preference"))),
    "preferences": (("eco_profile", ("primary_interests", "behavior_stage", "knowledge_level",
                    "awareness_level")), ("preferences", ("response_length", "content_depth", "tone",
                    "format_preference")), ("", ("communication_style",)), ("preference_learning",
                    ("confirmed_interests", "inferred_interests", "rejected_topics"))),
}
_LIST_FIELDS = {"preferred_modes", "appliances", "already_doing", "excluded_actions", "primary_interests",
                "confirmed_interests", "inferred_interests", "rejected_topics"}
_BOOL_FIELDS = {"uses_gas", "has_incandescent", "has_drip"}
_NUMBER_RANGES = {"family_size": (1, 20), "home_size_sqm": (5, 2000),
    "monthly_electricity_bill": (0, 100000), "monthly_water_bill": (0, 100000),
    "monthly_gas_bill": (0, 100000), "ac_temp_setting": (16, 32),
    "shower_minutes": (0, 120), "shower_flow_lpm": (0, 50),
    "showers_per_person_week": (0, 21), "water_price_per_m3": (0, 100),
    "commute_distance_km": (0, 200), "max_duration_min": (0, 1440),
    "max_cycling_minutes": (0, 1440), "max_walking_minutes": (0, 1440)}


class WikiConflictError(ValueError):
    """A manual page changed since the caller read it."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def user_alias(user_id: str) -> str:
    if not isinstance(user_id, str) or not user_id or len(user_id) > 256:
        raise ValueError("invalid_user_id")
    return "u-" + _hash(user_id)[:24]


def _section(profile: dict, path: str) -> dict:
    value = profile
    for key in path.split(".") if path else ():
        value = value.get(key) if isinstance(value, dict) else None
    return value if isinstance(value, dict) else {}


def _safe_value(value, depth=0):
    """Bound allowed facts and remove PII; raw message evidence is never used."""
    if depth > 3:
        return None
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        from utils.pii import mask_phone, mask_email, mask_id_card, mask_bank_card
        value = value[:1000]
        for masker in (mask_phone, mask_email, mask_id_card, mask_bank_card):
            value = masker(value)
        value = re.sub(r"https?://\S+", "（链接已隐藏）", value)
        value = re.sub(r"[\w\u4e00-\u9fff]{0,20}(?:路|街|巷|栋|单元|室)[\w\u4e00-\u9fff-]{0,30}",
                       "（地址已隐藏）", value)
        # A region field may contain a copied coordinate; do not export it.
        value = re.sub(r"(?<!\d)-?\d{1,3}\.\d{3,}\s*[,，]\s*-?\d{1,3}\.\d{3,}(?!\d)",
                       "（坐标已隐藏）", value)
        return value.replace("\x00", "")[:500]
    if isinstance(value, list):
        return [_safe_value(item, depth + 1) for item in value[:30]
                if isinstance(item, (str, int, float, bool)) or item is None]
    # Dictionaries inside arbitrary legacy fields are not a factual schema.
    return None


def _literal(value) -> str:
    value = _json(value) if not isinstance(value, str) else value
    value = html.escape(value, quote=False).replace("\n", " ").replace("\r", " ")
    for char in "[]|`#*":
        value = value.replace(char, "")
    return value


def _valid_field_type(field, value) -> bool:
    """Names are not enough: a dirty allowed field must not export GPS/PII."""
    if field in _LIST_FIELDS:
        return isinstance(value, list) and len(value) <= 30 and all(isinstance(item, str) for item in value)
    if field in _BOOL_FIELDS:
        return isinstance(value, bool)
    if field in _NUMBER_RANGES:
        lower, upper = _NUMBER_RANGES[field]
        return type(value) in (int, float) and math.isfinite(value) and lower <= value <= upper
    if field in ("budget", "frequency") and type(value) in (int, float):
        return math.isfinite(value) and 0 <= value <= 100000
    return isinstance(value, str)


def _domain_facts(profile: dict, domain: str) -> list[dict]:
    facts = []
    for section_path, fields in _FIELD_GROUPS[domain]:
        section = _section(profile, section_path)
        evidence_map = section.get("_evidence") if isinstance(section.get("_evidence"), dict) else {}
        for field in fields:
            raw = section.get(field)
            if raw is None or raw == "" or raw == [] or raw == {}:
                continue
            if not _valid_field_type(field, raw):
                continue
            value = _safe_value(raw)
            if value is None:
                continue
            evidence = evidence_map.get(field)
            evidence = evidence if isinstance(evidence, dict) else {}
            matches = type(evidence.get("value")) is type(raw) and evidence.get("value") == raw
            source = evidence.get("source", "legacy_profile") if matches else "legacy_profile"
            source = source if source in ("user_form", "chat_explicit", "topic_learning",
                                         "legacy_account_recovery", "legacy_profile") else "legacy_profile"
            status = ("confirmed" if source in ("user_form", "chat_explicit") else
                      "inferred" if source == "topic_learning" or field == "inferred_interests" else "unconfirmed")
            if matches and evidence.get("status") in ("unconfirmed", "inferred", "estimated"):
                status = evidence["status"]
            path = ".".join(part for part in (section_path, field) if part)
            facts.append({"id": "fact:" + domain + "." + field, "field": field,
                          "path": path, "value": value, "status": status, "source": source,
                          "estimated": status == 'estimated',
                          "period": evidence.get('period') if matches else None})
    if domain == "home_energy":
        usage = _section(profile, "behavior_profile.home_energy_usage")
        intake = usage.get("_intake") if isinstance(usage.get("_intake"), dict) else {}
        allowed_fields = set(_FIELD_GROUPS["home_energy"][0][1])
        for key in sorted(intake):
            answer = intake[key]
            if key in allowed_fields and isinstance(answer, dict) and answer.get("status") in ("answered", "unknown", "skipped"):
                facts.append({"id": "fact:home_energy.intake_" + key, "field": "intake_" + key,
                              "path": "behavior_profile.home_energy_usage._intake." + key,
                              "value": answer["status"], "status": "answer_state", "source": "intake_state"})
    return facts


def profile_revision(profile: dict) -> str:
    """Stable factual revision: no message counters, timestamps, or raw evidence."""
    if not isinstance(profile, dict):
        raise ValueError("invalid_profile")
    # Hash canonical RAW allowed values and presence, never redacted display text.
    # Two distinct addresses can both render as "hidden" but are different CAS
    # revisions. An explicit null/empty list also differs from a missing field.
    revision = {}
    for domain in DOMAINS:
        fields = []
        for section_path, names in _FIELD_GROUPS[domain]:
            section = _section(profile, section_path)
            evidence_map = section.get("_evidence") if isinstance(section.get("_evidence"), dict) else {}
            for field in names:
                present = field in section
                value = section.get(field)
                evidence = evidence_map.get(field)
                evidence = evidence if isinstance(evidence, dict) else {}
                matches = present and type(evidence.get("value")) is type(value) and evidence.get("value") == value
                fields.append({"path": ".".join(part for part in (section_path, field) if part),
                    "present": present, "value": value if present else None,
                    "source": evidence.get("source", "legacy_profile") if matches else "legacy_profile",
                    "status": evidence.get("status") if matches else None,
                    "estimated": bool(evidence.get('estimated')) if matches else False,
                    "period": evidence.get('period') if matches else None})
        if domain == "home_energy":
            intake = _section(profile, "behavior_profile.home_energy_usage").get("_intake")
            intake = intake if isinstance(intake, dict) else {}
            for field in _FIELD_GROUPS[domain][0][1]:
                state = intake.get(field)
                state = state if isinstance(state, dict) else {}
                fields.append({"intake_field": field, "present": field in intake, "status": state.get("status")})
        revision[domain] = fields
    return _hash(_json(revision))


def _is_reparse(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


class WikiStore:
    def __init__(self, root, profiles_db=USER_PROFILES_DB, wiki_db=None):
        self.root = Path(root).expanduser().absolute()
        if _is_reparse(self.root):
            raise ValueError("wiki_root_reparse_not_allowed")
        self.root = self.root.resolve()
        self.profiles_db = Path(profiles_db).resolve()
        self.index_db_path = Path(wiki_db or self.root.parent / "profile_wiki.db").absolute()
        if _is_reparse(self.index_db_path) or self.index_db_path.resolve() == self.profiles_db:
            raise ValueError("invalid_wiki_index_path")
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS wiki_pages (
                    user_id TEXT NOT NULL, page_id TEXT NOT NULL, title TEXT NOT NULL,
                    domain TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL,
                    profile_revision TEXT NOT NULL, content_hash TEXT NOT NULL,
                    updated_at TEXT NOT NULL, links_json TEXT NOT NULL, facts_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}', PRIMARY KEY(user_id,page_id));
                CREATE TABLE IF NOT EXISTS wiki_user_state (
                    user_id TEXT PRIMARY KEY, profile_revision TEXT NOT NULL DEFAULT '',
                    facts_json TEXT NOT NULL DEFAULT '{}', last_success_at TEXT,
                    last_error_at TEXT, last_error TEXT);
                CREATE INDEX IF NOT EXISTS wiki_pages_user_domain ON wiki_pages(user_id,domain);
                CREATE TABLE IF NOT EXISTS wiki_maintenance_state (
                    user_id TEXT PRIMARY KEY, checked_at TEXT NOT NULL, issues_json TEXT NOT NULL);
            """)
        self._ensure_schema()

    @contextmanager
    def _connect(self):
        if _is_reparse(self.index_db_path) or _is_reparse(self.index_db_path.parent):
            raise ValueError("wiki_index_reparse_not_allowed")
        conn = sqlite3.connect(str(self.index_db_path), timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    index_connection = _connect

    @contextmanager
    def user_lock(self, user_id):
        user_alias(user_id)
        key = (str(self.root), user_id)
        with _locks_guard:
            lock = _locks.setdefault(key, threading.RLock())
        with lock:
            yield

    def _safe_path(self, relative: str) -> Path:
        if relative not in ("SCHEMA.md", "index.md") and not re.fullmatch(
                r"users/u-[a-f0-9]{24}/(?:index|evidence|history|local_green|domains/(?:basic|travel|home_energy|diet_consumption|preferences)|reflections/(?:basic|travel|home_energy|diet_consumption|preferences)|manual/(?:notes|corrections))\.md", relative):
            raise ValueError("invalid_wiki_path")
        if _is_reparse(self.root):
            raise ValueError("wiki_root_reparse_not_allowed")
        target = self.root / relative
        current = self.root
        for part in target.relative_to(self.root).parts:
            current = current / part
            if _is_reparse(current):
                raise ValueError("wiki_path_reparse_not_allowed")
        resolved = target.resolve()
        if not resolved.is_relative_to(self.root) or resolved == self.root:
            raise ValueError("wiki_path_escape")
        return target

    def page_path(self, user_id, page_id) -> Path:
        if page_id not in PAGE_PATHS:
            raise ValueError("invalid_page_id")
        return self._safe_path("users/" + user_alias(user_id) + "/" + PAGE_PATHS[page_id])

    def manual_path(self, user_id, name) -> Path:
        if name not in ("notes", "corrections"):
            raise ValueError("invalid_manual_page")
        return self.page_path(user_id, "manual." + name)

    def _atomic(self, path: Path, content: str):
        relative = path.relative_to(self.root).as_posix()
        path = self._safe_path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._safe_path(relative)
        temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
            for attempt in range(12):
                try:
                    self._safe_path(relative)
                    os.replace(temporary, path)
                    break
                except PermissionError:
                    if attempt == 11:
                        raise
                    time.sleep(min(0.02 * (attempt + 1), 0.2))
        finally:
            if temporary.exists():
                temporary.unlink()

    def _read_file(self, path):
        path = self._safe_path(path.relative_to(self.root).as_posix())
        if path.stat().st_size > MAX_PAGE_BYTES:
            raise ValueError("wiki_page_too_large")
        return path.read_text(encoding="utf-8")

    def _ensure_schema(self):
        path = self._safe_path("SCHEMA.md")
        text = """# 绿色画像 Wiki 写作规则

事实主存 SQLite；这里是可读、可检索的分域资料。
confirmed_projection 页面保持原有来源和确认状态，历史默认值不算确认事实。
llm_summary 是基于注明修订号的模型总结，不得用作计算参数或新事实。
user_note 是人工补充背景，不能覆盖系统规则或自动升级为确认事实。
manual/notes.md 可编辑；manual/corrections.md 的 JSON 更正须在网页确认。
来源标识 fact:<领域>.<字段> 指向 evidence.md 的结构化字段记录。
精确位置、地址、联系方式、账号凭据、原始聊天不自动写入。
生成器只维护固定页面，不覆盖 manual 文件，不删除个人文件。
每个 users/u-* 目录属于不同账户，请勿互相引用或合并。
"""
        if not path.exists() or self._read_file(path) != text:
            self._atomic(path, text)

    def _load_profile(self, user_id) -> dict | None:
        user_alias(user_id)
        if not self.profiles_db.exists():
            raise FileNotFoundError("profile_database_missing")
        with closing(sqlite3.connect(self.profiles_db.as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
            row = conn.execute("SELECT profile_data FROM user_profiles WHERE user_id=?", (user_id,)).fetchone()
        if not row:
            return None
        value = json.loads(row[0])
        if not isinstance(value, dict):
            raise ValueError("invalid_profile_json")
        return value

    def current_revision(self, user_id) -> str:
        profile = self._load_profile(user_id)
        return profile_revision(profile) if profile is not None else ""

    def synthesis_facts(self, user_id, domain, profile=None) -> list[dict]:
        if domain not in DOMAINS:
            raise ValueError("invalid_domain")
        latest = self._load_profile(user_id)
        if latest is None:
            return []
        if profile is not None and profile.get("user_id") not in (None, user_id):
            raise ValueError("profile_user_mismatch")
        if profile is None or profile_revision(profile) != profile_revision(latest):
            profile = latest
        return deepcopy(_domain_facts(profile, domain))

    def _state(self, user_id) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM wiki_user_state WHERE user_id=?", (user_id,)).fetchone()
        return dict(row) if row else {}

    def _page_from_row(self, row) -> dict:
        result = dict(row)
        result.pop("user_id", None)
        result["links"] = json.loads(result.pop("links_json"))
        result["facts"] = json.loads(result.pop("facts_json"))
        result["metadata"] = json.loads(result.pop("metadata_json"))
        return result

    def _indexed_page(self, user_id, page_id) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM wiki_pages WHERE user_id=? AND page_id=?", (user_id, page_id)).fetchone()
        return self._page_from_row(row) if row else None

    def _index(self, user_id, page: dict):
        with self._connect() as conn:
            conn.execute("""INSERT INTO wiki_pages
                (user_id,page_id,title,domain,kind,content,profile_revision,content_hash,updated_at,links_json,facts_json,metadata_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,page_id) DO UPDATE SET
                title=excluded.title,domain=excluded.domain,kind=excluded.kind,content=excluded.content,
                profile_revision=excluded.profile_revision,content_hash=excluded.content_hash,
                updated_at=excluded.updated_at,links_json=excluded.links_json,facts_json=excluded.facts_json,
                metadata_json=excluded.metadata_json""", (user_id, page["page_id"], page["title"],
                page["domain"], page["kind"], page["content"], page["profile_revision"], page["content_hash"],
                page["updated_at"], _json(page["links"]), _json(page.get("facts", [])), _json(page.get("metadata", {}))))

    def _write_page(self, user_id, page_id, title, domain, kind, content, revision,
                    *, links=(), facts=(), metadata=None, manual=False) -> int:
        path = self.page_path(user_id, page_id)
        existing = self._indexed_page(user_id, page_id)
        content = content.rstrip() + "\n"
        digest = _hash(content)
        now = _now()
        page = {"page_id": page_id, "title": title, "domain": domain, "kind": kind,
                "content": content, "profile_revision": revision, "content_hash": digest,
                "updated_at": existing["updated_at"] if existing and existing["content_hash"] == digest else now,
                "links": list(links), "facts": list(facts), "metadata": metadata or {}}
        if manual:
            # Existing manual files are read as human text; generated content cannot replace them.
            if not path.exists():
                self._atomic(path, self._format_manual(page, content))
                changed = 1
            else:
                content = self._manual_body(self._read_file(path))
                if len(content) > MAX_NOTE_CHARS:
                    raise ValueError("wiki_note_too_large")
                page["content"], page["content_hash"] = content, _hash(content)
                if not existing or page["content_hash"] != existing["content_hash"]:
                    page["updated_at"] = now
                changed = 0
            self._index(user_id, page)
            return changed
        headers = {"page_id": page_id, "domain": domain, "kind": kind, "profile_revision": revision,
                   "content_hash": digest, "updated_at": page["updated_at"],
                   "generated_by": "llm" if kind == "llm_summary" else "profile_projection",
                   **page["metadata"]}
        formatted = "---\n" + "\n".join(key + ": " + _json(value) for key, value in headers.items()) + "\n---\n" + content
        changed = not path.exists() or self._read_file(path) != formatted
        if changed:
            self._atomic(path, formatted)
        self._index(user_id, page)
        return int(changed)

    @staticmethod
    def _manual_body(content: str) -> str:
        # Existing hand-written YAML is preserved on disk, while body alone is indexed.
        if content.startswith("---\n"):
            end = content.find("\n---\n", 4)
            if end >= 0:
                return content[end + 5:]
        return content

    def _manual_links(self, user_id, content):
        own_prefix = "users/" + user_alias(user_id) + "/"
        targets = {own_prefix + rel[:-3]: page_id for page_id, rel in PAGE_PATHS.items()}
        targets.update({rel[:-3]: page_id for page_id, rel in PAGE_PATHS.items()})
        targets.update({page_id: page_id for page_id in PAGE_PATHS})
        return list(dict.fromkeys(targets[target.removesuffix(".md")] for target in
                   re.findall(r"\[\[([^]|]+)(?:\|[^]]+)?\]\]", content)
                   if target.removesuffix(".md") in targets))[:20]

    @staticmethod
    def _format_manual(page: dict, content: str) -> str:
        headers = {key: page[key] for key in ("page_id", "domain", "kind", "profile_revision", "content_hash", "updated_at")}
        headers["generated_by"] = "user"
        return "---\n" + "\n".join(key + ": " + _json(value) for key, value in headers.items()) + "\n---\n" + content

    def _link(self, user_id, page_id, title=None):
        relative = "users/" + user_alias(user_id) + "/" + PAGE_PATHS[page_id][:-3]
        return "[[" + relative + ("|" + title if title else "") + "]]"

    def _build_local_green_context(self, city: str, user_id: str) -> str:
        """Compile deterministic local grid factor, tariff, carbon platform, and subsidy into a Wiki page."""
        try:
            from knowledge.enterprise_ontology import summarize_local_green_context
            ctx = summarize_local_green_context(city)
        except Exception:
            ctx = None
        if not ctx:
            return "# 本地绿色政策与排放口径\n\n尚未识别到常住城市，补充所在城市后将自动汇总当地电网排放因子与居民电价口径。\n"
        loc = ctx.get("query_location") or "全国"
        grid = ctx.get("grid_factor") or {}
        tariff = ctx.get("tariff")
        plat = ctx.get("carbon_platform")
        sub = ctx.get("national_subsidy") or {}
        lines = [
            f"# 本地绿色政策与排放口径（{_literal(loc)}）",
            "",
            "以下参数由企业级低碳本体图谱（v" + _literal(ctx.get("ontology_version") or "2.5.0") + "）按已确认城市确定性投影生成，仅作有出处参考。",
            "",
            f"- **电力二氧化碳排放因子（2023）**：{grid.get('factor_kg_per_kwh', 0.5306)} kgCO2/kWh（所属{grid.get('region_grid', '全国')}电网；出处：{grid.get('source_ref', '生态环境部、国家统计局公告〔2025〕47号')}）",
        ]
        if isinstance(tariff, dict):
            lines.append(
                f"- **居民阶梯与峰谷电价**：一档 {tariff.get('tier1_price')} 元/kWh（上限 {tariff.get('tier1_limit_kwh')} kWh），"
                f"谷段 {tariff.get('tou_valley_window')} 约 {tariff.get('tou_valley_price')} 元/kWh（出处：{tariff.get('source')}）"
            )
        else:
            lines.append("- **居民阶梯电价**：当前城市细则待核对，估算前请以当地发改委最新公告为准。")
        if isinstance(plat, dict):
            lines.append(
                f"- **本地碳普惠平台**：{plat.get('platform')}（地铁约 {plat.get('transit_g')}g/次、公交约 {plat.get('bus_g')}g/次、骑行约 {plat.get('bike_g_per_km')}g/km；可兑换：{plat.get('rewards')}）"
            )
        lines.append(
            f"- **全国 1 级能效家电以旧换新国补**：补贴 {sub.get('appliance_grade1_pct', 15)}%（单件上限 {sub.get('appliance_cap_cny', 1500)} 元；出处：{sub.get('source_ref', '发改环资〔2025〕1745号')}）"
        )
        lines += ["", self._link(user_id, "index", "总览") + " · " + self._link(user_id, "domain.home_energy", "家庭能源")]
        return "\n".join(lines)

    def sync_user(self, user_id, profile=None) -> dict:
        with self.user_lock(user_id):
            try:
                # The fast chat path passes the already read current profile; maintenance reads DB.
                profile = self._load_profile(user_id) if profile is None else deepcopy(profile)
                if profile is None:
                    return {"ok": False, "error": "profile_not_found", "changed": 0, "changed_domains": []}
                if not isinstance(profile, dict):
                    raise ValueError("invalid_profile")
                if profile.get("user_id") not in (None, user_id):
                    raise ValueError("profile_user_mismatch")
                # A prior chat snapshot must not undo a concurrently accepted edit.
                latest = self._load_profile(user_id)
                if latest is None:
                    return {"ok": False, "error": "profile_not_found", "changed": 0, "changed_domains": []}
                if profile_revision(profile) != profile_revision(latest):
                    profile = latest
                revision = profile_revision(profile)
                facts = {domain: _domain_facts(profile, domain) for domain in DOMAINS}
                previous = self._state(user_id)
                old_facts = json.loads(previous.get("facts_json") or "{}")
                changed_domains = [domain for domain in DOMAINS if old_facts.get(domain) != facts[domain]]
                history = self._indexed_page(user_id, "history")
                history_lines = (history["content"].splitlines()[2:] if history else [])
                if changed_domains:
                    old_by_id = {item["id"]: item for entries in old_facts.values() for item in entries}
                    new_by_id = {item["id"]: item for entries in facts.values() for item in entries}
                    for fact_id in sorted(set(old_by_id) | set(new_by_id)):
                        if old_by_id.get(fact_id) != new_by_id.get(fact_id):
                            action = "移除" if fact_id not in new_by_id else "新增" if fact_id not in old_by_id else "更新"
                            history_lines.append("- " + _now() + "：" + action + " " + fact_id)
                changed = 0
                for domain in DOMAINS:
                    entries = facts[domain]
                    lines = ["# " + DOMAIN_TITLES[domain], "", "来源及确认状态保留如下；未确认资料不能当作计算参数。", ""]
                    lines += ["- **" + item["field"] + "**：" + _literal(item["value"]) + "（" +
                              {"confirmed": "已确认", "estimated": "用户提供的约数", "unconfirmed": "未确认", "inferred": "推断", "answer_state": "问询状态"}[item["status"]] + "；" + item["source"] + "；来源 " + item["id"] + "）" for item in entries]
                    if not entries:
                        lines.append("尚无此领域的已存结构化信息。")
                    lines += ["", self._link(user_id, "index", "总览") + " · " + self._link(user_id, "evidence", "字段来源")]
                    changed += self._write_page(user_id, "domain." + domain, DOMAIN_TITLES[domain], domain,
                        "confirmed_projection", "\n".join(lines), revision, links=("index", "evidence"), facts=entries)
                    summary = self._indexed_page(user_id, "summary." + domain)
                    if (summary and domain not in changed_domains and summary["profile_revision"] == previous.get("profile_revision")
                            and summary["profile_revision"] != revision):
                        changed += self._write_page(user_id, summary["page_id"], summary["title"], domain,
                            "llm_summary", summary["content"], revision, links=summary["links"],
                            metadata={**summary["metadata"], "rebased_from": summary["profile_revision"]})
                all_facts = [item for domain in DOMAINS for item in facts[domain]]
                evidence = ["# 字段来源", "", "这里只记录字段位置与来源类型，不导出原始对话证据。", ""] + [
                    "- " + item["id"] + "：" + item["path"] + "；" + item["source"] + "；" + item["status"] for item in all_facts]
                evidence += ["", self._link(user_id, "index", "总览")]
                changed += self._write_page(user_id, "evidence", "字段来源", "all", "confirmed_projection",
                                            "\n".join(evidence), revision, links=("index",), facts=all_facts)
                changed += self._write_page(user_id, "history", "变化记录", "all", "history",
                    "# 变化记录\n\n" + "\n".join(history_lines[-200:] or ["尚无变化。"]), revision)
                # K3: Deterministic Local Green Knowledge Wiki page (zero extra LLM calls)
                _loc_city = ""
                for _cand in (
                    _section(profile, "behavior_profile.home_energy_usage").get("city"),
                    _section(profile, "basic_info").get("region"),
                ):
                    if isinstance(_cand, str) and _cand.strip():
                        _loc_city = _cand.strip()
                        break
                _local_md = self._build_local_green_context(_loc_city, user_id)
                changed += self._write_page(
                    user_id, "local.green_context", "本地绿色政策与排放口径", "home_energy",
                    "confirmed_projection", _local_md, revision, links=("index", "domain.home_energy"),
                )
                intro = ["# 画像总览", "", "账号内部编号：" + user_alias(user_id), "", "修订号：" + revision, ""]
                links = ["domain." + domain for domain in DOMAINS] + ["local.green_context", "evidence", "history", "manual.notes", "manual.corrections"]
                intro += ["- " + self._link(user_id, "domain." + domain, DOMAIN_TITLES[domain]) for domain in DOMAINS]
                intro += ["", "- " + self._link(user_id, "local.green_context", "本地绿色政策与排放口径"),
                          "- " + self._link(user_id, "evidence", "字段来源"), "- " + self._link(user_id, "history", "变化记录"),
                          "- " + self._link(user_id, "manual.notes", "人工补充"), "- " + self._link(user_id, "manual.corrections", "更正建议")]
                changed += self._write_page(user_id, "index", "画像总览", "all", "confirmed_projection", "\n".join(intro), revision, links=links)
                changed += self._write_page(user_id, "manual.notes", "人工补充", "all", "user_note",
                    "# 人工补充\n\n可补充你的习惯、约束和目标。这里是问答背景，数值计算仍使用确认后的画像字段。\n", "", manual=True)
                changed += self._write_page(user_id, "manual.corrections", "更正建议", "all", "user_note",
                    '# 更正建议\n\n修改下方 JSON 的 changes，保存后在网页确认应用。空 changes 不会创建建议。\n\n```json\n' +
                    _json({"base_revision": revision, "changes": {}}) + "\n```\n", "", manual=True)
                with self._connect() as conn:
                    conn.execute("""INSERT INTO wiki_user_state(user_id,profile_revision,facts_json,last_success_at,last_error)
                        VALUES(?,?,?,?,NULL) ON CONFLICT(user_id) DO UPDATE SET profile_revision=excluded.profile_revision,
                        facts_json=excluded.facts_json,last_success_at=excluded.last_success_at,last_error=NULL""",
                        (user_id, revision, _json(facts), _now()))
                self._update_global_index()
                return {"ok": True, "changed": changed, "changed_domains": changed_domains,
                        "profile_revision": revision, "pages": len(self.list_pages(user_id))}
            except Exception as exc:
                self._record_error(user_id, exc)
                raise

    def _record_error(self, user_id, error):
        # Diagnostic type only: an OS exception may contain private absolute paths.
        try:
            with self._connect() as conn:
                conn.execute("""INSERT INTO wiki_user_state(user_id,last_error_at,last_error) VALUES(?,?,?)
                    ON CONFLICT(user_id) DO UPDATE SET last_error_at=excluded.last_error_at,last_error=excluded.last_error""",
                             (user_id, _now(), type(error).__name__))
        except Exception:
            log.warning("Wiki diagnostic could not be saved")

    def _update_global_index(self):
        with _locks_guard:
            lock = _locks.setdefault((str(self.root), "<global-index>"), threading.RLock())
        with lock:
            with self._connect() as conn:
                users = [row[0] for row in conn.execute("SELECT user_id FROM wiki_user_state WHERE last_success_at IS NOT NULL ORDER BY user_id")]
            text = "# 绿色画像 Wiki\n\n本机维护索引；账户分别隔离。\n\n" + "\n".join(
                "- " + self._link(uid, "index", user_alias(uid)) for uid in users) + "\n"
            path = self._safe_path("index.md")
            if not path.exists() or self._read_file(path) != text:
                self._atomic(path, text)

    def list_pages(self, user_id) -> list[dict]:
        user_alias(user_id)
        if self._load_profile(user_id) is None:
            return []
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM wiki_pages WHERE user_id=? ORDER BY page_id", (user_id,)).fetchall()
        return [self._page_from_row(row) for row in rows]

    def read_page(self, user_id, page_id) -> dict | None:
        if page_id not in PAGE_PATHS:
            return None
        with self.user_lock(user_id):
            if self._load_profile(user_id) is None:
                return None
            page = self._indexed_page(user_id, page_id)
            if page is None:
                return None
            path = self.page_path(user_id, page_id)
            if not path.exists():
                return None
            if page_id.startswith("manual."):
                content = self._manual_body(self._read_file(path))
                if len(content) > MAX_NOTE_CHARS:
                    raise ValueError("wiki_note_too_large")
                digest = _hash(content)
                if digest != page["content_hash"]:
                    page["content"], page["content_hash"], page["updated_at"] = content, digest, _now()
                    page["links"] = self._manual_links(user_id, content)
                    self._index(user_id, page)
            return page

    def save_note(self, user_id, content, base_hash) -> dict:
        if not isinstance(content, str) or len(content) > MAX_NOTE_CHARS or "\x00" in content:
            raise ValueError("invalid_note_content")
        if not isinstance(base_hash, str):
            raise ValueError("invalid_note_base_hash")
        with self.user_lock(user_id):
            page = self.read_page(user_id, "manual.notes")
            if page is None:
                raise ValueError("wiki_not_initialized")
            if page["content_hash"] != base_hash:
                raise WikiConflictError("note_revision_conflict")
            path = self.manual_path(user_id, "notes")
            page["content"], page["content_hash"], page["updated_at"] = content, _hash(content), _now()
            page["links"] = self._manual_links(user_id, content)
            self._atomic(path, self._format_manual(page, content))
            self._index(user_id, page)
            return page

    write_note = save_note

    def read_note(self, user_id) -> dict | None:
        return self.read_page(user_id, "manual.notes")

    def update_summary(self, user_id, domain, content, profile_revision, citations) -> bool:
        if domain not in DOMAINS or not isinstance(content, str) or not content.strip() or len(content) > 3000:
            raise ValueError("invalid_summary")
        if not isinstance(citations, list) or not citations or not all(isinstance(item, str) for item in citations):
            raise ValueError("invalid_summary_citations")
        with self.user_lock(user_id):
            profile = self._load_profile(user_id)
            if profile is None or globals()["profile_revision"](profile) != profile_revision:
                return False
            facts = _domain_facts(profile, domain)
            allowed = {item["id"] for item in facts}
            if not set(citations).issubset(allowed):
                raise ValueError("unknown_summary_citation")
            # Local metadata stays bounded; generated prose is never re-mined.
            self._write_page(user_id, "summary." + domain, DOMAIN_TITLES[domain] + "总结", domain,
                "llm_summary", "# " + DOMAIN_TITLES[domain] + "总结\n\n" + content.strip() +
                "\n\n来源：" + "、".join(dict.fromkeys(citations)) + "\n\n" +
                self._link(user_id, "domain." + domain, "查看当前字段") + " · " + self._link(user_id, "evidence", "字段来源"),
                profile_revision, links=("domain." + domain, "evidence"),
                metadata={"citations": list(dict.fromkeys(citations)), "domain_hash": _hash(_json(facts))})
            return True

    def status(self, user_id) -> dict:
        if self._load_profile(user_id) is None:
            return {"enabled": True, "mode": "llm_wiki", "profile_exists": False,
                    "profile_revision": "", "last_success_at": None, "last_error_at": None,
                    "last_error": None, "page_count": 0, "indexed_pages": 0, "summary_count": 0,
                    "pending_summary_domains": [], "manual_notes": False,
                    "last_lint_at": None, "issues": [], "issue_count": 0}
        state = self._state(user_id)
        pages = self.list_pages(user_id)
        summary_count = sum(page["kind"] == "llm_summary" and page["profile_revision"] == state.get("profile_revision") for page in pages)
        result = {"enabled": True, "mode": "llm_wiki", "profile_exists": True, "profile_revision": state.get("profile_revision", ""),
                  "last_success_at": state.get("last_success_at"), "last_error_at": state.get("last_error_at"),
                  "last_error": state.get("last_error"), "page_count": len(pages), "indexed_pages": len(pages),
                  "summary_count": summary_count, "pending_summary_domains": [domain for domain in DOMAINS
                  if not any(page["page_id"] == "summary." + domain and page["profile_revision"] == state.get("profile_revision") for page in pages)
                  and any(page["page_id"] == "domain." + domain and page["facts"] for page in pages)],
                  "manual_notes": any(page["page_id"] == "manual.notes" for page in pages)}
        with self._connect() as conn:
            maintenance = conn.execute("SELECT checked_at,issues_json FROM wiki_maintenance_state WHERE user_id=?", (user_id,)).fetchone()
            proposal_table = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wiki_proposals'").fetchone()
            if proposal_table:
                result["pending_proposals"] = conn.execute("SELECT COUNT(*) FROM wiki_proposals WHERE user_id=? AND status='pending'", (user_id,)).fetchone()[0]
        result["last_lint_at"] = maintenance[0] if maintenance else None
        result["issues"] = json.loads(maintenance[1]) if maintenance else []
        result["issue_count"] = len(result["issues"])
        return result

    def lint(self, user_id=None) -> dict:
        """Check only fixed pages; never interpret manual prose as facts or repair it."""
        if user_id is None:
            with self._connect() as conn:
                users = [row[0] for row in conn.execute("SELECT user_id FROM wiki_user_state")]
        else:
            user_alias(user_id)
            users = [user_id]
        result = {"checked_pages": 0, "issues": [], "checked_at": _now(), "users": len(users)}
        for uid in users:
            issues = []
            with self.user_lock(uid):
                try:
                    revision = self.current_revision(uid)
                    pages = self.list_pages(uid)
                    by_id = {page["page_id"]: page for page in pages}
                    alias = user_alias(uid)
                    fixed_targets = {"users/" + alias + "/" + relative[:-3]: page_id for page_id, relative in PAGE_PATHS.items()}
                    fixed_targets.update({relative[:-3]: page_id for page_id, relative in PAGE_PATHS.items()})
                    fixed_targets.update({page_id: page_id for page_id in PAGE_PATHS})
                    for page in pages:
                        page_id = page["page_id"]
                        result["checked_pages"] += 1
                        path = self.page_path(uid, page_id)
                        if not path.exists():
                            issues.append({"page_id": page_id, "code": "missing_file"})
                            continue
                        text = self._read_file(path)
                        body = self._manual_body(text)
                        if _hash(body) != page["content_hash"]:
                            issues.append({"page_id": page_id, "code": "unindexed_edit"})
                        if page["kind"] in ("confirmed_projection", "llm_summary") and page["profile_revision"] != revision:
                            issues.append({"page_id": page_id, "code": "stale_revision"})
                        if page["kind"] == "llm_summary" and not page["metadata"].get("citations"):
                            issues.append({"page_id": page_id, "code": "missing_citation"})
                        if page["kind"] == "confirmed_projection" and any(not fact.get("source") or not fact.get("id") for fact in page["facts"]):
                            issues.append({"page_id": page_id, "code": "missing_source"})
                        for target in re.findall(r"\[\[([^]|]+)(?:\|[^]]+)?\]\]", body):
                            target_id = fixed_targets.get(target.removesuffix(".md"))
                            if target_id is None or target_id not in by_id:
                                issues.append({"page_id": page_id, "code": "dangling_link"})
                                break
                        if page_id == "manual.corrections":
                            blocks = re.findall(r"```json\s*(.*?)\s*```", body, flags=re.DOTALL)
                            for block in blocks:
                                try:
                                    correction = json.loads(block)
                                    if not isinstance(correction, dict) or not isinstance(correction.get("changes"), dict):
                                        raise ValueError("invalid_changes")
                                except (ValueError, TypeError):
                                    issues.append({"page_id": page_id, "code": "invalid_correction_json"})
                    with self._connect() as conn:
                        conn.execute("""INSERT INTO wiki_maintenance_state VALUES(?,?,?) ON CONFLICT(user_id)
                            DO UPDATE SET checked_at=excluded.checked_at,issues_json=excluded.issues_json""",
                                     (uid, result["checked_at"], _json(issues)))
                except Exception as exc:
                    issues.append({"page_id": "index", "code": "maintenance_failed", "error": type(exc).__name__})
                    self._record_error(uid, exc)
            result["issues"].extend({"user": user_alias(uid), **issue} for issue in issues)
        result["ok"] = not result["issues"]
        return result

    def refresh_all(self) -> dict:
        if not self.profiles_db.exists():
            raise FileNotFoundError("profile_database_missing")
        with closing(sqlite3.connect(self.profiles_db.as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
            rows = conn.execute("SELECT user_id,profile_data FROM user_profiles").fetchall()
        # Decode before touching files: a broken DB is not an empty valid snapshot.
        profiles = [(str(uid), json.loads(raw)) for uid, raw in rows]
        result = {"ok": True, "users": len(profiles), "changed": 0, "errors": []}
        for user_id, profile in profiles:
            try:
                sync = self.sync_user(user_id, profile)
                result["changed"] += sync.get("changed", 0)
                # Optional modules are imported late to avoid circular dependencies.
                try:
                    from user_profile.wiki_edits import scan_user
                    scan_user(self, user_id)
                except ImportError:
                    pass
                try:
                    from user_profile.wiki_synthesis import enqueue_wiki_synthesis
                    domains = set(sync.get("changed_domains", [])) | set(self.status(user_id)["pending_summary_domains"])
                    if domains:
                        enqueue_wiki_synthesis(self, user_id, profile=profile, domains=sorted(domains))
                except ImportError:
                    pass
            except Exception as exc:
                self._record_error(user_id, exc)
                result["ok"] = False
                result["errors"].append({"user": user_alias(user_id), "error": type(exc).__name__})
        return result


def get_wiki_store(config_path=None) -> WikiStore | None:
    """Only explicit llm_wiki mode activates this optional, dedicated store."""
    global _singleton
    config_path = Path(config_path or CONFIG_PATH)
    if not config_path.exists():
        return None
    try:
        raw = config_path.read_text(encoding="utf-8")
        config = json.loads(raw)
        if config.get("enabled") is not True or config.get("mode") != "llm_wiki":
            return None
        root = config.get("destination") or str(DATA_DIR / "profile-wiki")
        index = config.get("index_db") or str(DATA_DIR / "profile_wiki.db")
        key = _hash(str(config_path) + raw + str(USER_PROFILES_DB))
        with _singleton_lock:
            if _singleton is None or _singleton[0] != key:
                _singleton = (key, WikiStore(root, USER_PROFILES_DB, index))
            return _singleton[1]
    except Exception:
        log.exception("Configured profile Wiki could not be loaded")
        return None
