"""
检索器 - 从知识库中检索相关文档
支持语义检索、倒排索引 BM25 检索、以及三路召回（向量 + BM25 + 问题改写）RRF 融合
"""

from collections import Counter
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

script_path = Path(__file__).resolve()
project_root = script_path.parent.parent.parent
if str(project_root / "src") not in sys.path:
    sys.path.insert(0, str(project_root / "src"))


@dataclass
class RetrievalResult:
    """检索结果"""

    id: str
    content: str
    metadata: Dict[str, Any]
    score: float
    query: str

    def get_summary(self, max_length: int = 200) -> str:
        """获取摘要"""
        if len(self.content) <= max_length:
            return self.content

        truncated = self.content[:max_length]
        last_period = truncated.rfind("。")
        if last_period > max_length * 0.7:
            return truncated[: last_period + 1]
        return truncated + "..."

    def get_evidence_window(self, query: str = "", max_length: int = 560) -> str:
        """查询中心证据窗口：优先锚定含公式/数值/单位与查询关键词的段落与表行，避免盲目 200 字截断。"""
        text = str(self.content or "")
        if len(text) <= max_length:
            return text
        q = str(query or self.query or "").strip()
        if not q:
            return self.get_summary(max_length=max_length)
        terms = [t.lower() for t in re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9_.]+", q) if len(t) >= 2]
        lines = text.splitlines()
        if len(lines) >= 2:
            best_idx = 0
            best_score = -1
            for idx, ln in enumerate(lines):
                low = ln.lower()
                sc = sum(2 for t in terms if t in low)
                if re.search(r"\d+(?:\.\d+)?\s*(?:kgco2|gco2|kwh|元|%|℃|°c|m³|m3)", low):
                    sc += 1
                if sc > best_score:
                    best_score = sc
                    best_idx = idx
            selected = [lines[best_idx]]
            used = len(lines[best_idx])
            lo, hi = best_idx - 1, best_idx + 1
            while used < max_length and (lo >= 0 or hi < len(lines)):
                added = False
                if hi < len(lines) and used + len(lines[hi]) + 1 <= max_length:
                    selected.append(lines[hi])
                    used += len(lines[hi]) + 1
                    hi += 1
                    added = True
                if lo >= 0 and used + len(lines[lo]) + 1 <= max_length:
                    selected.insert(0, lines[lo])
                    used += len(lines[lo]) + 1
                    lo -= 1
                    added = True
                if not added:
                    break
            window = "\n".join(selected).strip()
            if window:
                return window[:max_length]
        low_text = text.lower()
        pos = -1
        for t in terms:
            pos = low_text.find(t)
            if pos != -1:
                break
        if pos <= 0:
            return text[:max_length]
        start = max(0, pos - max_length // 3)
        end = min(len(text), start + max_length)
        snippet = text[start:end]
        return ("…" if start > 0 else "") + snippet + ("…" if end < len(text) else "")


class Retriever:
    """检索器基类"""

    def __init__(self, vector_store, embedder, reranker=None):
        self.vector_store = vector_store
        self.embedder = embedder
        self.reranker = reranker

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        filter_metadata: Dict[str, Any] = None,
        min_score: float = 0.0,
    ) -> List[RetrievalResult]:
        raise NotImplementedError


class SemanticRetriever(Retriever):
    """语义检索器 - 基于向量相似度"""

    def __init__(self, vector_store, embedder, reranker=None, default_top_k: int = 5):
        super().__init__(vector_store, embedder, reranker)
        self.default_top_k = default_top_k

    def retrieve(
        self,
        query: str,
        top_k: int = None,
        filter_metadata: Dict[str, Any] = None,
        min_score: float = 0.3,
    ) -> List[RetrievalResult]:
        top_k = top_k or self.default_top_k
        query_embedding = self.embedder.encode(query)
        results = self.vector_store.search(
            query_embedding=query_embedding,
            top_k=top_k * 2,
            filter_metadata=filter_metadata,
        )
        retrieval_results = []
        for r in results:
            if r["score"] >= min_score:
                retrieval_results.append(
                    RetrievalResult(
                        id=r["id"],
                        content=r["content"],
                        metadata=r.get("metadata", {}),
                        score=r["score"],
                        query=query,
                    )
                )
        if self.reranker and retrieval_results:
            retrieval_results = self._rerank(query, retrieval_results)
        return retrieval_results[:top_k]

    def _rerank(self, query: str, results: List[RetrievalResult]) -> List[RetrievalResult]:
        query_keywords = set(query.lower().split())

        def rerank_score(result: RetrievalResult) -> float:
            content_lower = result.content.lower()
            keyword_matches = sum(1 for kw in query_keywords if kw in content_lower)
            keyword_score = keyword_matches / max(len(query_keywords), 1)
            return result.score * 0.7 + keyword_score * 0.3

        return sorted(results, key=rerank_score, reverse=True)


class BM25Retriever(Retriever):
    """BM25 检索器 - 倒排索引 + 缓存词频的高速关键词检索"""

    def __init__(self, documents: List[Dict] = None):
        self.documents = list(documents or [])
        self._doc_freq: Dict[str, int] = {}
        self._idf: Dict[str, float] = {}
        self._postings: Dict[str, List[tuple]] = {}
        self._doc_len: List[int] = []
        self._avg_doc_len = 0.0
        self.k1 = 1.5
        self.b = 0.75

        if self.documents:
            self._build_index()

    def _build_index(self):
        self._doc_freq = {}
        self._postings = {}
        self._doc_len = []
        n_docs = len(self.documents)
        total_len = 0

        for idx, doc in enumerate(self.documents):
            content = doc.get("content", "")
            terms = self._tokenize(content)
            dlen = len(terms)
            self._doc_len.append(dlen)
            total_len += dlen
            counts = Counter(terms)
            for term, tf in counts.items():
                self._doc_freq[term] = self._doc_freq.get(term, 0) + 1
                self._postings.setdefault(term, []).append((idx, tf))

        self._avg_doc_len = total_len / max(n_docs, 1)
        self._idf = {
            term: math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
            for term, df in self._doc_freq.items()
        }

    def _tokenize(self, text: str) -> List[str]:
        text = str(text or "").lower()
        tokens = []
        for token in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9_.]+", text):
            if re.fullmatch(r"[\u4e00-\u9fff]+", token):
                if len(token) == 1:
                    tokens.append(token)
                else:
                    tokens.extend(token[i: i + 2] for i in range(len(token) - 1))
            else:
                tokens.append(token)
        return tokens

    def _get_term_freq(self, doc_content: str, term: str) -> int:
        return self._tokenize(doc_content).count(term.lower())

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        filter_metadata: Dict[str, Any] = None,
        min_score: float = 0.0,
    ) -> List[RetrievalResult]:
        if not self.documents:
            return []
        query_terms = self._tokenize(query)
        scores_by_idx: Dict[int, float] = {}
        avg_dl = max(self._avg_doc_len, 1.0)
        k1 = self.k1
        b = self.b

        for term in query_terms:
            idf = self._idf.get(term)
            if idf is None:
                continue
            for idx, tf in self._postings.get(term, ()):
                doc_len = self._doc_len[idx]
                term_score = idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * doc_len / avg_dl))
                scores_by_idx[idx] = scores_by_idx.get(idx, 0.0) + term_score

        scored = []
        for idx, score in scores_by_idx.items():
            if score <= min_score:
                continue
            doc = self.documents[idx]
            metadata = doc.get("metadata", {})
            if filter_metadata and not all(metadata.get(k) == v for k, v in filter_metadata.items()):
                continue
            scored.append((score, idx))

        scored.sort(key=lambda item: item[0], reverse=True)
        results = []
        for score, idx in scored[:top_k]:
            doc = self.documents[idx]
            results.append(
                RetrievalResult(
                    id=doc.get("id", str(idx)),
                    content=doc["content"],
                    metadata=doc.get("metadata", {}),
                    score=score,
                    query=query,
                )
            )
        return results

    def add_documents(self, documents: List[Dict]):
        self.documents.extend(documents)
        self._build_index()

    def clear(self):
        self.documents.clear()
        self._doc_freq.clear()
        self._idf.clear()
        self._postings.clear()
        self._doc_len.clear()
        self._avg_doc_len = 0.0


class HybridRetriever(Retriever):
    """三路召回混合检索器（向量 + BM25 关键词 + 问题改写多子查询）+ RRF 融合"""

    def __init__(
        self,
        vector_store,
        embedder,
        bm25_documents: List[Dict] = None,
        semantic_weight: float = 0.6,
        bm25_weight: float = 0.4,
        rewrite_weight: float = 0.85,
        fusion_mode: str = "rrf",
        rrf_k: int = 60,
        enable_query_rewrite: bool = True,
    ):
        self.semantic_retriever = SemanticRetriever(vector_store, embedder)
        self.bm25_retriever = BM25Retriever(bm25_documents)
        self.semantic_weight = semantic_weight
        self.bm25_weight = bm25_weight
        self.rewrite_weight = rewrite_weight
        self.fusion_mode = fusion_mode  # "rrf" (default) | "legacy_weighted"
        self.rrf_k = max(1, int(rrf_k))
        self.enable_query_rewrite = bool(enable_query_rewrite)
        self.last_trace: Dict[str, Any] = {}

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        filter_metadata: Dict[str, Any] = None,
        min_score: float = 0.0,
    ) -> List[RetrievalResult]:
        pool_k = max(top_k, 10)
        semantic_results = self.semantic_retriever.retrieve(
            query, top_k=pool_k, filter_metadata=filter_metadata, min_score=min_score * 0.5
        )
        bm25_results = self.bm25_retriever.retrieve(
            query, top_k=pool_k, filter_metadata=filter_metadata, min_score=min_score * 0.3
        )

        # Preserve legacy raw-weighted path strictly for reproducible A/B ablation
        if self.fusion_mode == "legacy_weighted":
            combined: Dict[str, Dict] = {}
            for r in semantic_results:
                combined[r.id] = {"result": r, "semantic_score": r.score, "bm25_score": 0.0}
            for r in bm25_results:
                if r.id in combined:
                    combined[r.id]["bm25_score"] = r.score
                else:
                    combined[r.id] = {"result": r, "semantic_score": 0.0, "bm25_score": r.score}
            results = []
            for data in combined.values():
                combined_score = (
                    data["semantic_score"] * self.semantic_weight
                    + data["bm25_score"] * self.bm25_weight
                )
                r = data["result"]
                results.append(
                    RetrievalResult(
                        id=r.id,
                        content=r.content,
                        metadata=r.metadata,
                        score=combined_score,
                        query=query,
                    )
                )
            results.sort(key=lambda x: x.score, reverse=True)
            self.last_trace = {
                "fusion_mode": "legacy_weighted",
                "vector_hits": len(semantic_results),
                "bm25_hits": len(bm25_results),
                "rewrite_hits": 0,
            }
            return results[:top_k]

        # Path 3: Domain query rewriting & multi-query expansion
        rewrite_results: List[RetrievalResult] = []
        rewritten_queries: List[str] = []
        if self.enable_query_rewrite:
            try:
                from rag.query_rewriter import rewrite_query

                rw = rewrite_query(query)
                candidates = []
                if rw.expanded_query and rw.expanded_query != query:
                    candidates.append(rw.expanded_query)
                candidates.extend(rw.sub_queries[:2])
                rewritten_queries = candidates[:3]
                seen_rw: Dict[str, RetrievalResult] = {}
                for sq in rewritten_queries:
                    for r in self.bm25_retriever.retrieve(
                        sq, top_k=max(5, top_k), filter_metadata=filter_metadata, min_score=0.0
                    ):
                        if r.id not in seen_rw or r.score > seen_rw[r.id].score:
                            seen_rw[r.id] = r
                    for r in self.semantic_retriever.retrieve(
                        sq, top_k=max(4, top_k // 2), filter_metadata=filter_metadata, min_score=0.0
                    ):
                        if r.id not in seen_rw:
                            seen_rw[r.id] = r
                rewrite_results = sorted(seen_rw.values(), key=lambda x: x.score, reverse=True)[:pool_k]
            except Exception:
                rewrite_results = []

        # Reciprocal Rank Fusion (RRF) — immune to Chroma L2 vs BM25 scale mismatch
        rrf_scores: Dict[str, float] = {}
        by_id: Dict[str, RetrievalResult] = {}
        k = float(self.rrf_k)

        def _accumulate(items: List[RetrievalResult], weight: float) -> None:
            for rank, item in enumerate(items, start=1):
                by_id.setdefault(item.id, item)
                rrf_scores[item.id] = rrf_scores.get(item.id, 0.0) + weight / (k + rank)

        _accumulate(semantic_results, 1.0)
        _accumulate(bm25_results, 1.0)
        if rewrite_results:
            _accumulate(rewrite_results, self.rewrite_weight)

        results = []
        for doc_id, rrf_score in rrf_scores.items():
            item = by_id[doc_id]
            meta = dict(item.metadata or {})
            tier = str(meta.get("authority_tier") or "")
            if tier == "A":
                rrf_score *= 1.08
            elif tier == "B":
                rrf_score *= 1.04
            results.append(
                RetrievalResult(
                    id=item.id,
                    content=item.content,
                    metadata=meta,
                    score=rrf_score,
                    query=query,
                )
            )
        results.sort(key=lambda x: x.score, reverse=True)
        self.last_trace = {
            "fusion_mode": "rrf",
            "rrf_k": self.rrf_k,
            "vector_hits": len(semantic_results),
            "bm25_hits": len(bm25_results),
            "rewrite_hits": len(rewrite_results),
            "rewritten_queries": rewritten_queries,
        }
        return results[:top_k]

    def update_bm25_documents(self, documents: List[Dict]):
        self.bm25_retriever.clear()
        self.bm25_retriever.add_documents(documents)
