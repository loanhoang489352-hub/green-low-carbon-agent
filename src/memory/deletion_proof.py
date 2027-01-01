"""Unified 6-store cross-memory deletion coordinator and verifiable DeletionProof.

Coordinates atomic-style deletion + tombstone propagation + post-deletion
zero-residue verification across:
  1. short_term (ShortTermMemory archive filter)
  2. structured (StructuredMemory semantic/episodic + withdrawn_chat_sources)
  3. cognitive (CodexMemoryService / CognitiveMemoryHub)
  4. profile_graph (UserProfileManager chat_explicit facts & graph projections)
  5. wiki (WikiStore derived pages + memory projections)
  6. legacy_long_term (LongTermMemory + legacy_tombstones with monotonic deletion_epoch)

Independent `user_form` facts and other users' records are strictly preserved.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

import paths
from memory.archive_search import message_digest, source_keys


STORE_NAMES = (
    "short_term",
    "structured",
    "cognitive",
    "profile_graph",
    "wiki",
    "legacy_long_term",
)


@dataclass
class StoreDeletionRecord:
    store: str
    status: str = "VERIFIED"  # VERIFIED | FAILED
    deleted_count: int = 0
    tombstoned: bool = False
    post_verify_query_count: int = 0
    residue_count: int = 0
    verified: bool = True
    error: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DeletionProof:
    user_id: str
    target_id: str
    tombstone_version: int
    deletion_epoch: int
    status: str  # VERIFIED_COMPLETE | PARTIAL_FAILED
    failed_stores: List[str]
    stores: Dict[str, Dict[str, Any]]
    zero_residue_verified: bool
    proof_digest: str
    verified_at: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def compute_proof_digest(
    user_id: str,
    target_id: str,
    tombstone_version: int,
    stores: Dict[str, Dict[str, Any]],
    zero_residue_verified: bool,
    *,
    deletion_epoch: int = 1,
    status: str = "VERIFIED_COMPLETE",
    failed_stores: Optional[Sequence[str]] = None,
) -> str:
    payload = {
        "user_id": user_id,
        "target_id": target_id,
        "tombstone_version": int(tombstone_version),
        "deletion_epoch": int(deletion_epoch),
        "status": status,
        "failed_stores": list(failed_stores or ()),
        "stores": stores,
        "zero_residue_verified": bool(zero_residue_verified),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _matches_any_keyword(text: str, kw_lowers: Sequence[str]) -> bool:
    if not kw_lowers:
        return False
    low = str(text or "").lower()
    return any(kw in low for kw in kw_lowers)


class UnifiedDeletionCoordinator:
    """Coordinates deletion, tombstone propagation, and zero-residue verification across 6 stores."""

    def __init__(
        self,
        *,
        short_term=None,
        structured=None,
        codex_memory=None,
        profile_manager=None,
        wiki_store=None,
        long_term=None,
    ) -> None:
        self._short_term = short_term
        self._structured = structured
        self._codex_memory = codex_memory
        self._profile_manager = profile_manager
        self._wiki_store = wiki_store
        self._long_term = long_term

    def _get_short_term(self):
        if self._short_term is None:
            from memory.short_term import ShortTermMemory

            self._short_term = ShortTermMemory()
        return self._short_term

    def _get_structured(self):
        if self._structured is None:
            from memory.structured import StructuredMemory

            self._structured = StructuredMemory()
        return self._structured

    def _get_codex_memory(self):
        if self._codex_memory is None:
            from memory.codex_memory import get_codex_memory_service

            self._codex_memory = get_codex_memory_service()
        return self._codex_memory

    def _get_profile_manager(self):
        if self._profile_manager is None:
            from user_profile.user_profile import UserProfileManager

            self._profile_manager = UserProfileManager(paths.USER_PROFILES_DB)
        return self._profile_manager

    def _get_wiki_store(self):
        if self._wiki_store is None:
            from user_profile.wiki_store import WikiStore

            self._wiki_store = WikiStore(
                root=paths.DATA_DIR / "profile-wiki",
                profiles_db=paths.USER_PROFILES_DB,
            )
        return self._wiki_store

    def _get_long_term(self):
        if self._long_term is None:
            from memory.long_term import LongTermMemory

            self._long_term = LongTermMemory()
        return self._long_term

    def _collect_cognitive_context(
        self,
        codex,
        user_id: str,
        memory_id: Optional[str],
        kw_list: List[str],
        conversation_id: Optional[str],
    ) -> tuple[set[str], List[str], Optional[str]]:
        digests: set[str] = set()
        extra_keywords: List[str] = []
        inferred_cid = conversation_id
        if codex is None or not hasattr(codex, "db_path") or not Path(codex.db_path).is_file():
            return digests, extra_keywords, inferred_cid
        try:
            with closing(sqlite3.connect(str(codex.db_path), timeout=5)) as conn:
                if memory_id:
                    for row in conn.execute(
                        "SELECT message_hash FROM memory_sources WHERE user_id=? AND episode_id=?",
                        (user_id, memory_id),
                    ):
                        if row[0]:
                            digests.add(row[0])
                    ep = conn.execute(
                        "SELECT summary, source_ref FROM episodic_memories WHERE user_id=? AND episode_id=?",
                        (user_id, memory_id),
                    ).fetchone()
                    if ep:
                        summary, ep_ref = ep[0] or "", ep[1] or ""
                        if summary:
                            digests.update(source_keys(summary))
                            if not kw_list:
                                extra_keywords.append(summary)
                        if not inferred_cid and ep_ref.startswith("conversation:"):
                            parts = ep_ref.split(":")
                            if len(parts) >= 2 and parts[1]:
                                inferred_cid = parts[1]
        except Exception:
            pass
        return digests, extra_keywords, inferred_cid

    def forget_with_proof(
        self,
        user_id: str,
        *,
        memory_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        keywords: Sequence[str] = (),
        source_ref: Optional[str] = None,
        fact_key: Optional[str] = None,
        tombstone_version: int = 1,
        deletion_epoch: Optional[int] = None,
    ) -> DeletionProof:
        """Coordinate deletion across all 6 stores and emit a verifiable DeletionProof."""
        uid = str(user_id or "").strip()
        if not uid:
            raise ValueError("user_id is required")

        kw_list = list(dict.fromkeys(str(k).strip() for k in (keywords or ()) if str(k).strip()))
        target_id = (
            memory_id
            or fact_key
            or source_ref
            or (kw_list[0] if kw_list else f"user:{uid}")
        )

        # Pre-collect source digests/keywords from cognitive store before deleting
        digests: set[str] = set()
        for kw in kw_list:
            digests.update(source_keys(kw))
        if source_ref:
            m = re.fullmatch(r"conversation:([^:]+)(?::([0-9a-f]{64}))?", source_ref)
            if m:
                if not conversation_id:
                    conversation_id = m.group(1)
                if m.group(2):
                    digests.add(m.group(2))
                digests.add(m.group(1))
            else:
                digests.update(source_keys(source_ref))

        try:
            codex_preview = self._get_codex_memory()
            c_digests, extra_kws, inferred_cid = self._collect_cognitive_context(
                codex_preview, uid, memory_id, kw_list, conversation_id
            )
            digests.update(c_digests)
            for ek in extra_kws:
                if ek not in kw_list:
                    kw_list.append(ek)
            if not conversation_id and inferred_cid:
                conversation_id = inferred_cid
        except Exception:
            pass

        kw_lowers = [k.lower() for k in kw_list]
        records: Dict[str, StoreDeletionRecord] = {}
        failed_stores: List[str] = []
        effective_epoch = int(deletion_epoch) if deletion_epoch is not None else int(tombstone_version)

        # ------------------------------------------------------------------
        # 1. cognitive (CodexMemoryService / CognitiveMemoryHub)
        # ------------------------------------------------------------------
        try:
            codex = self._get_codex_memory()
            deleted_cog = 0
            if memory_id:
                if codex.forget_item(uid, memory_id):
                    deleted_cog += 1
            if kw_lowers and hasattr(codex, "hub"):
                for ep in codex.hub.list_episodes(uid, include_superseded=False, limit=100):
                    ep_id = ep.get("episode_id") or ep.get("memory_id")
                    content = str(ep.get("content") or ep.get("summary") or "")
                    if ep_id and _matches_any_keyword(content, kw_lowers):
                        if codex.forget_item(uid, ep_id):
                            deleted_cog += 1

            # Post-deletion residue check
            residue_cog = 0
            overview = codex.get_overview(uid)
            active_eps = overview.get("episodes") or []
            for ep in active_eps:
                ep_id = ep.get("episode_id") or ep.get("memory_id")
                content = str(ep.get("content") or ep.get("summary") or "")
                if (memory_id and ep_id == memory_id) or _matches_any_keyword(content, kw_lowers):
                    residue_cog += 1
            tier0 = str(overview.get("tier0_summary") or "")
            if kw_lowers and _matches_any_keyword(tier0, kw_lowers):
                residue_cog += 1

            rec = StoreDeletionRecord(
                store="cognitive",
                status="VERIFIED" if residue_cog == 0 else "FAILED",
                deleted_count=deleted_cog,
                tombstoned=bool(deleted_cog or digests),
                post_verify_query_count=residue_cog,
                residue_count=residue_cog,
                verified=residue_cog == 0,
                details={"memory_id": memory_id, "active_episodes": len(active_eps)},
            )
            records["cognitive"] = rec
            if not rec.verified:
                failed_stores.append("cognitive")
        except Exception as exc:
            failed_stores.append("cognitive")
            records["cognitive"] = StoreDeletionRecord(
                store="cognitive",
                status="FAILED",
                deleted_count=0,
                tombstoned=False,
                post_verify_query_count=-1,
                residue_count=-1,
                verified=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        # ------------------------------------------------------------------
        # 2. structured (StructuredMemory) - preserves user_form:* facts!
        # ------------------------------------------------------------------
        try:
            structured = self._get_structured()
            before_rows = structured.recall(uid, limit=30)
            deleted_struct = 0
            if digests:
                structured.withdraw_chat_sources(uid, digests)
            after_withdraw = structured.recall(uid, limit=30)
            deleted_struct += max(0, len(before_rows) - len(after_withdraw))

            for row in after_withdraw:
                row_ref = str(row.get("source_ref") or "")
                # Never delete independent user_form facts unless explicitly targeted by that exact source_ref
                if row_ref.startswith("user_form:") and row_ref != source_ref:
                    continue
                row_key = str(row.get("memory_key") or "")
                row_val_text = json.dumps(row.get("value"), ensure_ascii=False)
                match_key = bool(fact_key and (row_key == fact_key or row_key.endswith("." + fact_key)))
                match_ref = bool(source_ref and row_ref == source_ref)
                match_kw = _matches_any_keyword(f"{row_key} {row_val_text}", kw_lowers)
                if match_key or match_ref or match_kw:
                    if structured.forget(uid, row["kind"], row_key):
                        deleted_struct += 1

            # Post-deletion residue check (independent user_form:* excluded)
            residue_struct = 0
            remaining_struct = structured.recall(uid, limit=30)
            for row in remaining_struct:
                row_ref = str(row.get("source_ref") or "")
                if row_ref.startswith("user_form:") and row_ref != source_ref:
                    continue
                row_key = str(row.get("memory_key") or "")
                row_val_text = json.dumps(row.get("value"), ensure_ascii=False)
                if (
                    (fact_key and (row_key == fact_key or row_key.endswith("." + fact_key)))
                    or (source_ref and row_ref == source_ref)
                    or _matches_any_keyword(f"{row_key} {row_val_text}", kw_lowers)
                ):
                    residue_struct += 1

            rec = StoreDeletionRecord(
                store="structured",
                status="VERIFIED" if residue_struct == 0 else "FAILED",
                deleted_count=deleted_struct,
                tombstoned=bool(digests),
                post_verify_query_count=residue_struct,
                residue_count=residue_struct,
                verified=residue_struct == 0,
                details={"remaining_active_facts": len(remaining_struct)},
            )
            records["structured"] = rec
            if not rec.verified:
                failed_stores.append("structured")
        except Exception as exc:
            failed_stores.append("structured")
            records["structured"] = StoreDeletionRecord(
                store="structured",
                status="FAILED",
                deleted_count=0,
                tombstoned=False,
                post_verify_query_count=-1,
                residue_count=-1,
                verified=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        # ------------------------------------------------------------------
        # 3. profile_graph (UserProfileManager) - preserves user_form facts!
        # ------------------------------------------------------------------
        try:
            pm = self._get_profile_manager()
            deleted_profile = 0
            if digests:
                from user_profile.conversation_facts import retract_chat_evidence

                retract_chat_evidence(pm, uid, digests)

            if fact_key or kw_lowers:
                def _mutate_chat_only(profile):
                    nonlocal deleted_profile
                    changed = False
                    behavior = profile.get("behavior_profile") or {}
                    sections = [
                        profile.get(k)
                        for k in ("basic_info", "preferences", "preference_learning", "eco_profile")
                    ] + list(behavior.values())
                    for section in sections:
                        if not isinstance(section, dict):
                            continue
                        evidence = section.get("_evidence") or {}
                        for field_name, item in list(evidence.items()):
                            if not isinstance(item, dict) or item.get("source") != "chat_explicit":
                                continue
                            val_text = json.dumps(section.get(field_name), ensure_ascii=False)
                            ev_text = str(item.get("evidence") or "")
                            if (
                                (fact_key and (field_name == fact_key or fact_key.endswith("." + field_name)))
                                or _matches_any_keyword(f"{field_name} {val_text} {ev_text}", kw_lowers)
                            ):
                                section.pop(field_name, None)
                                evidence.pop(field_name, None)
                                deleted_profile += 1
                                changed = True
                    return profile if changed else False

                pm.mutate_profile(uid, _mutate_chat_only)

            # Post-deletion residue check on chat_explicit fields only
            residue_profile = 0
            prof = pm.get_profile(uid, refresh=True) or {}
            behavior = prof.get("behavior_profile") or {}
            sections = [
                prof.get(k)
                for k in ("basic_info", "preferences", "preference_learning", "eco_profile")
            ] + list(behavior.values())
            for section in sections:
                if not isinstance(section, dict):
                    continue
                evidence = section.get("_evidence") or {}
                for field_name, item in evidence.items():
                    if not isinstance(item, dict) or item.get("source") != "chat_explicit":
                        continue
                    if item.get("source_digest") in digests:
                        residue_profile += 1
                        continue
                    val_text = json.dumps(section.get(field_name), ensure_ascii=False)
                    ev_text = str(item.get("evidence") or "")
                    if (
                        (fact_key and (field_name == fact_key or fact_key.endswith("." + field_name)))
                        or _matches_any_keyword(f"{field_name} {val_text} {ev_text}", kw_lowers)
                    ):
                        residue_profile += 1

            rec = StoreDeletionRecord(
                store="profile_graph",
                status="VERIFIED" if residue_profile == 0 else "FAILED",
                deleted_count=deleted_profile,
                tombstoned=bool(digests),
                post_verify_query_count=residue_profile,
                residue_count=residue_profile,
                verified=residue_profile == 0,
                details={"chat_explicit_retracted": deleted_profile},
            )
            records["profile_graph"] = rec
            if not rec.verified:
                failed_stores.append("profile_graph")
        except Exception as exc:
            failed_stores.append("profile_graph")
            records["profile_graph"] = StoreDeletionRecord(
                store="profile_graph",
                status="FAILED",
                deleted_count=0,
                tombstoned=False,
                post_verify_query_count=-1,
                residue_count=-1,
                verified=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        # ------------------------------------------------------------------
        # 4. short_term (ShortTermMemory archive + codex filter_history)
        # ------------------------------------------------------------------
        try:
            stm = self._get_short_term()
            codex = self._get_codex_memory()
            cids: List[str] = []
            if conversation_id:
                cids.append(conversation_id)
            else:
                for conv in stm.list_conversations(uid, limit=50):
                    if conv.get("conversation_id"):
                        cids.append(conv["conversation_id"])

            filtered_count = 0
            residue_stm = 0
            for cid in cids:
                try:
                    history = stm.get_archived_history(cid, user_id=uid)
                except (LookupError, RuntimeError):
                    continue
                if not history:
                    continue

                # Ensure any matching user message is suppressed in memory_sources
                extra_hashes: set[str] = set()
                for msg in history:
                    if not isinstance(msg, dict) or msg.get("role") != "user":
                        continue
                    content = str(msg.get("content") or "")
                    if (source_keys(content) & digests) or _matches_any_keyword(content, kw_lowers):
                        extra_hashes.update(source_keys(content))

                if extra_hashes and hasattr(codex, "db_path") and Path(codex.db_path).is_file():
                    tomb_ep = f"tombstone:{message_digest(target_id)[:16]}"
                    with closing(sqlite3.connect(str(codex.db_path), timeout=5)) as conn, conn:
                        conn.executemany(
                            "INSERT OR IGNORE INTO memory_sources VALUES (?,?,?)",
                            [(uid, tomb_ep, h) for h in extra_hashes],
                        )

                filtered = codex.filter_history(uid, history)
                filtered_count += max(0, len(history) - len(filtered))

                for msg in filtered:
                    if not isinstance(msg, dict) or msg.get("role") != "user":
                        continue
                    content = str(msg.get("content") or "")
                    if (source_keys(content) & digests) or _matches_any_keyword(content, kw_lowers):
                        residue_stm += 1

            rec = StoreDeletionRecord(
                store="short_term",
                status="VERIFIED" if residue_stm == 0 else "FAILED",
                deleted_count=filtered_count,
                tombstoned=bool(filtered_count or digests),
                post_verify_query_count=residue_stm,
                residue_count=residue_stm,
                verified=residue_stm == 0,
                details={"conversations_checked": len(cids), "messages_filtered": filtered_count},
            )
            records["short_term"] = rec
            if not rec.verified:
                failed_stores.append("short_term")
        except Exception as exc:
            failed_stores.append("short_term")
            records["short_term"] = StoreDeletionRecord(
                store="short_term",
                status="FAILED",
                deleted_count=0,
                tombstoned=False,
                post_verify_query_count=-1,
                residue_count=-1,
                verified=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        # ------------------------------------------------------------------
        # 5. wiki (WikiStore derived pages + memory_summary.md / MEMORY.md)
        # ------------------------------------------------------------------
        try:
            wiki = self._get_wiki_store()
            wiki_updated = 0
            if wiki is not None and hasattr(wiki, "sync_user"):
                try:
                    sync_res = wiki.sync_user(uid)
                    if isinstance(sync_res, dict):
                        wiki_updated += int(sync_res.get("changed", 0))
                except FileNotFoundError:
                    # Profile DB may not exist yet for a brand-new synthetic user
                    pass

            # Also check derived memory projection markdown files on disk if present
            residue_wiki = 0
            from user_profile.wiki_store import user_alias

            wiki_roots: List[Path] = []
            if wiki is not None and hasattr(wiki, "root"):
                wiki_roots.append(Path(wiki.root))
            try:
                codex = self._get_codex_memory()
                if codex is not None and hasattr(codex, "db_path"):
                    cand = Path(codex.db_path).parent / "profile-wiki"
                    if cand not in wiki_roots:
                        wiki_roots.append(cand)
            except Exception:
                pass

            for wroot in wiki_roots:
                ufolder = wroot / "users" / user_alias(uid)
                for fname in ("memory_summary.md", "MEMORY.md"):
                    fpath = ufolder / fname
                    if fpath.is_file():
                        text = fpath.read_text(encoding="utf-8")
                        if kw_lowers and _matches_any_keyword(text, kw_lowers):
                            # Re-sync clean empty/current memory page
                            cleaned = "# 核心记忆摘要\n\n暂无记忆\n" if fname == "memory_summary.md" else "# 个人记忆索引\n\n"
                            fpath.write_text(cleaned, encoding="utf-8")
                            wiki_updated += 1
                            text = fpath.read_text(encoding="utf-8")
                            if _matches_any_keyword(text, kw_lowers):
                                residue_wiki += 1

            if wiki is not None and hasattr(wiki, "list_pages"):
                for page in wiki.list_pages(uid):
                    pid = str(page.get("page_id") or "")
                    # Skip manual user notes & immutable audit history
                    if pid.startswith("manual.") or pid == "history":
                        continue
                    content = str(page.get("content") or "")
                    if kw_lowers and _matches_any_keyword(content, kw_lowers):
                        residue_wiki += 1

            rec = StoreDeletionRecord(
                store="wiki",
                status="VERIFIED" if residue_wiki == 0 else "FAILED",
                deleted_count=wiki_updated,
                tombstoned=True,
                post_verify_query_count=residue_wiki,
                residue_count=residue_wiki,
                verified=residue_wiki == 0,
                details={"pages_resynced": wiki_updated},
            )
            records["wiki"] = rec
            if not rec.verified:
                failed_stores.append("wiki")
        except Exception as exc:
            failed_stores.append("wiki")
            records["wiki"] = StoreDeletionRecord(
                store="wiki",
                status="FAILED",
                deleted_count=0,
                tombstoned=False,
                post_verify_query_count=-1,
                residue_count=-1,
                verified=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        # ------------------------------------------------------------------
        # 6. legacy_long_term (LongTermMemory + legacy_tombstones)
        # ------------------------------------------------------------------
        try:
            ltm = self._get_long_term()
            ltm_res = ltm.purge_matching(
                uid,
                keywords=kw_list,
                content_digests=list(digests),
                tombstone_key=f"del:{target_id}",
                tombstone_version=tombstone_version,
                deletion_epoch=effective_epoch,
            )
            effective_epoch = max(effective_epoch, int(ltm_res.get("deletion_epoch", 1)))
            residue_ltm = int(ltm_res.get("residue_count", 0))
            for kw in kw_list:
                hits = ltm.search_memories(uid, kw, limit=5)
                residue_ltm += len(hits)

            rec = StoreDeletionRecord(
                store="legacy_long_term",
                status="VERIFIED" if residue_ltm == 0 else "FAILED",
                deleted_count=int(ltm_res.get("deleted_memories", 0))
                + int(ltm_res.get("deleted_preferences", 0)),
                tombstoned=int(ltm_res.get("tombstones_added", 0)) > 0,
                post_verify_query_count=residue_ltm,
                residue_count=residue_ltm,
                verified=residue_ltm == 0,
                details=ltm_res,
            )
            records["legacy_long_term"] = rec
            if not rec.verified:
                failed_stores.append("legacy_long_term")
        except Exception as exc:
            failed_stores.append("legacy_long_term")
            records["legacy_long_term"] = StoreDeletionRecord(
                store="legacy_long_term",
                status="FAILED",
                deleted_count=0,
                tombstoned=False,
                post_verify_query_count=-1,
                residue_count=-1,
                verified=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        stores_dict = {name: records[name].to_dict() for name in STORE_NAMES}
        zero_residue_verified = (
            not failed_stores
            and all(
                records[name].status == "VERIFIED"
                and records[name].verified
                and records[name].post_verify_query_count == 0
                for name in STORE_NAMES
            )
        )
        proof_status = "VERIFIED_COMPLETE" if zero_residue_verified else "PARTIAL_FAILED"
        proof_digest = compute_proof_digest(
            uid,
            target_id,
            tombstone_version,
            stores_dict,
            zero_residue_verified,
            deletion_epoch=effective_epoch,
            status=proof_status,
            failed_stores=failed_stores,
        )
        return DeletionProof(
            user_id=uid,
            target_id=target_id,
            tombstone_version=int(tombstone_version),
            deletion_epoch=effective_epoch,
            status=proof_status,
            failed_stores=list(failed_stores),
            stores=stores_dict,
            zero_residue_verified=zero_residue_verified,
            proof_digest=proof_digest,
            verified_at=datetime.now(timezone.utc).isoformat(),
        )
