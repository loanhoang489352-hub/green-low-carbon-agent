"""Knowledge Classification Storage Router.

Routes each knowledge document according to its information structure:
  - vector_text: narrative guides, lifestyle playbooks, news explanations -> Vector DB + BM25
  - ontology_reasoning: structured factors, tariffs, policies, causal rules -> Neo4j Ontology + summary anchor
  - hybrid: both narrative explanation and multi-hop reasoning facts -> Vector/BM25 AND Neo4j Ontology

Also detects raw scraped portal dumps / navigation noise so low-signal bulk scrapes
do not hijack high-precision vector/BM25 retrieval slots.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple


STORAGE_CLASSES = frozenset({"vector_text", "ontology_reasoning", "hybrid"})

_REASONING_MARKERS = (
    "排放因子", "kgco2", "gco2/pkm", "阶梯电价", "峰谷", "分时电价",
    "以旧换新", "补贴", "cop", "apf", "gb 12021", "gb 21455",
    "t/acef", "if-then", "ttm", "com-b", "tpb", "碳普惠", "v2g",
    "基准线", "硬约束", "障碍", "推理规则",
)
_PORTAL_NOISE_PATTERNS = (
    r"(?:首页|导航|登录|注册|版权所有|京ICP备).{0,60}(?:首页|导航|登录|注册|更多|友情链接)",
    r"(?:https?://[^\s]+\s*){12,}",
)


@dataclass(frozen=True)
class StorageDecision:
    path: str
    storage_class: str          # vector_text | ontology_reasoning | hybrid
    store_in_vector: bool
    store_in_neo4j: bool
    vector_mode: str            # full_chunks | summary_anchor | skip_noise
    is_noisy_dump: bool
    reasons: Tuple[str, ...]
    authority_tier: str = "D"
    domain: str = "general"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def parse_yaml_frontmatter(content: str) -> Tuple[Dict[str, str], str]:
    """Lightweight, zero-crash YAML frontmatter extractor."""
    text = (content or "").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    parts = text.split("\n---\n", 1)
    if len(parts) != 2:
        return {}, text
    header_raw, body = parts[0][4:], parts[1]
    meta: Dict[str, str] = {}
    for line in header_raw.splitlines():
        if ":" not in line or line.lstrip().startswith("#"):
            continue
        k, _, v = line.partition(":")
        key = k.strip()
        val = v.strip().strip("\"'")
        if key:
            meta[key] = val
    return meta, body


def detect_portal_noise(path_str: str, content: str, meta: Dict[str, str]) -> Tuple[bool, List[str]]:
    """Detect raw portal homepage dumps / mega-scrapes that poison RAG recall."""
    reasons: List[str] = []
    rel = path_str.replace("\\", "/")
    if "/_quarantine/" in f"/{rel}" or "/_versions/" in f"/{rel}":
        return True, ["quarantined_or_versioned_path"]

    length = len(content or "")
    # Curated docs in curated_v2/ or evidence/ or methods/ are never auto-marked noisy
    if any(rel.startswith(prefix) for prefix in ("curated_v2/", "evidence/", "methods/", "basic/", "guide/")):
        return False, []

    if length > 60_000 and not meta.get("storage_class"):
        reasons.append(f"oversized_unstructured_scrape:{length}_chars")

    if re.search(r"(?:首页|新闻中心|专题汇总)", Path(rel).stem) and length < 6000:
        # Check density of nav links vs prose
        link_lines = sum(1 for ln in content.splitlines() if "http" in ln or ln.strip().startswith("- ["))
        if link_lines >= 12:
            reasons.append("portal_homepage_link_dump")

    sample = (content or "")[:8000]
    for pat in _PORTAL_NOISE_PATTERNS:
        if re.search(pat, sample):
            reasons.append("portal_navigation_noise")
            break

    return bool(reasons), reasons


def classify_document(path_str: str, content: str) -> StorageDecision:
    """Classify one markdown knowledge document into vector_text / ontology_reasoning / hybrid."""
    meta, body = parse_yaml_frontmatter(content)
    rel = path_str.replace("\\", "/")
    authority = str(meta.get("authority_tier") or "D")
    domain = str(meta.get("domain") or meta.get("category") or Path(rel).parent.name or "general")

    noisy, noise_reasons = detect_portal_noise(rel, content, meta)
    if noisy:
        return StorageDecision(
            path=rel,
            storage_class="vector_text",
            store_in_vector=False,
            store_in_neo4j=False,
            vector_mode="skip_noise",
            is_noisy_dump=True,
            reasons=tuple(noise_reasons),
            authority_tier=authority,
            domain=domain,
        )

    declared = str(meta.get("storage_class") or "").strip().lower()
    if declared in STORAGE_CLASSES:
        if declared == "ontology_reasoning":
            return StorageDecision(
                path=rel,
                storage_class="ontology_reasoning",
                store_in_vector=True,
                store_in_neo4j=True,
                vector_mode="summary_anchor",
                is_noisy_dump=False,
                reasons=("explicit_frontmatter:ontology_reasoning",),
                authority_tier=authority,
                domain=domain,
            )
        if declared == "hybrid":
            return StorageDecision(
                path=rel,
                storage_class="hybrid",
                store_in_vector=True,
                store_in_neo4j=True,
                vector_mode="full_chunks",
                is_noisy_dump=False,
                reasons=("explicit_frontmatter:hybrid",),
                authority_tier=authority,
                domain=domain,
            )
        return StorageDecision(
            path=rel,
            storage_class="vector_text",
            store_in_vector=True,
            store_in_neo4j=False,
            vector_mode="full_chunks",
            is_noisy_dump=False,
            reasons=("explicit_frontmatter:vector_text",),
            authority_tier=authority,
            domain=domain,
        )

    # Heuristic classification when frontmatter omits storage_class
    lowered = body.lower()
    hits = [m for m in _REASONING_MARKERS if m in lowered]
    table_rows = sum(1 for ln in body.splitlines() if ln.strip().startswith("|") and ln.count("|") >= 3)
    formula_hits = len(re.findall(r"(?:公式|=|×|÷|kgco2|gco2|kwh/m|元/kwh|元/度)", lowered))
    reasons: List[str] = []

    if len(hits) >= 4 and (table_rows >= 4 or formula_hits >= 3):
        reasons.append(f"structured_reasoning_signals:{len(hits)}")
        if len(body) > 2200:
            return StorageDecision(
                path=rel,
                storage_class="hybrid",
                store_in_vector=True,
                store_in_neo4j=True,
                vector_mode="full_chunks",
                is_noisy_dump=False,
                reasons=tuple(reasons + ["narrative_plus_reasoning"]),
                authority_tier=authority,
                domain=domain,
            )
        return StorageDecision(
            path=rel,
            storage_class="ontology_reasoning",
            store_in_vector=True,
            store_in_neo4j=True,
            vector_mode="summary_anchor",
            is_noisy_dump=False,
            reasons=tuple(reasons),
            authority_tier=authority,
            domain=domain,
        )

    if len(hits) >= 2:
        return StorageDecision(
            path=rel,
            storage_class="hybrid",
            store_in_vector=True,
            store_in_neo4j=True,
            vector_mode="full_chunks",
            is_noisy_dump=False,
            reasons=(f"moderate_reasoning_signals:{len(hits)}",),
            authority_tier=authority,
            domain=domain,
        )

    return StorageDecision(
        path=rel,
        storage_class="vector_text",
        store_in_vector=True,
        store_in_neo4j=False,
        vector_mode="full_chunks",
        is_noisy_dump=False,
        reasons=("narrative_text_default",),
        authority_tier=authority,
        domain=domain,
    )


def summarize_corpus_routing(root: Path) -> Dict[str, Any]:
    """Audit classification distribution across a knowledge base directory."""
    root = Path(root)
    counts = {"vector_text": 0, "ontology_reasoning": 0, "hybrid": 0, "skipped_noise": 0}
    decisions: List[Dict[str, Any]] = []
    if not root.is_dir():
        return {"counts": counts, "decisions": decisions}
    for md in sorted(root.rglob("*.md")):
        if md.is_symlink():
            continue
        rel = md.relative_to(root).as_posix()
        content = md.read_text(encoding="utf-8", errors="replace")
        dec = classify_document(rel, content)
        if dec.is_noisy_dump:
            counts["skipped_noise"] += 1
        else:
            counts[dec.storage_class] += 1
        decisions.append(dec.to_dict())
    return {"counts": counts, "total_files": len(decisions), "decisions": decisions}


__all__ = [
    "STORAGE_CLASSES",
    "StorageDecision",
    "parse_yaml_frontmatter",
    "detect_portal_noise",
    "classify_document",
    "summarize_corpus_routing",
]
