"""
RAG 引擎 - 检索增强生成的核心引擎
整合嵌入、存储、检索和生成
"""

# Windows UTF-8 encoding setup - Only if not already wrapped (avoid duplicate wrapping)
import sys

if sys.platform == "win32":
    import io

    if not isinstance(sys.stdout, io.TextIOWrapper) or sys.stdout.encoding != "utf-8":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from pathlib import Path

script_path = Path(__file__).resolve()
project_root = script_path.parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from typing import List, Dict, Any, Optional
from dataclasses import dataclass
import uuid
import hashlib
import time
import threading

from .embedder import Embedder, create_embedder
from .vector_store import VectorStore, Document, create_vector_store
from .retriever import Retriever, SemanticRetriever, HybridRetriever, RetrievalResult
from .reranker import Reranker, RerankConfig, get_reranker
from knowledge.ontology import normalize_document_metadata
from paths import VECTOR_DB_DIR

# P5-F: 模块级 logger
try:
    from observability import get_logger

    _logger = get_logger("rag.engine")
except Exception:
    import logging

    _logger = logging.getLogger("rag.engine")


@dataclass
class RAGConfig:
    """RAG 配置"""

    enabled: bool = True
    provider: str = "sentence-transformers"  # sentence-transformers, openai
    embedding_model: str = "paraphrase-multilingual-MiniLM-L12-v2"
    vector_store_type: str = "chroma"  # chroma, faiss, inmemory
    persist_directory: str = str(VECTOR_DB_DIR)
    collection_name: str = "knowledge_base"
    default_top_k: int = 5
    # P6.S.9: 预过滤。HybridRetriever 综合分 = semantic*0.6 + bm25*0.4,
    # 真实相关文档常在 0.01-0.04 区间(MiniLM + ChromaDB 1/(1+d²)),
    # 0.05 预过滤基本不挡召回,主要靠 post_filter + 相对阈值
    min_similarity: float = 0.05
    hybrid_search: bool = True  # 是否启用混合搜索
    semantic_weight: float = 0.6  # 语义权重
    # P6.S.9: 后置兜底 — 绝对下界(很低的最小值,主要靠相对阈值过滤)
    # 真实召回分常在 0.01-0.04,设 0.005 仅挡掉完全不相关;
    # 真要过滤"0.04 噪声"靠 max_score * 0.3 相对阈值
    post_filter_threshold: float = 0.005
    # P6.S.9: 初始候选倍数 (top_k=5 → 5*4=20 候选 → rerank → top_k=5)
    initial_fetch_multiplier: int = 4
    # P6.S.9: 相对下界 — 仅保留 max_score * 此比例 以上的文档
    relative_threshold_ratio: float = 0.3
    # P8.R1: Rerank 开关(默认开启,BGE-reranker-base 精排)
    rerank_enabled: bool = True
    rerank_model: str = "BAAI/bge-reranker-base"
    rerank_top_k_input: int = 20  # 精排候选数(从 hybrid 召回多少)
    rerank_use_fp16: bool = False  # FP16(需 GPU)


class RAGEngine:
    """
    RAG 引擎
    提供完整的检索增强生成能力
    """

    def __init__(self, config: RAGConfig = None):
        self.config = config or RAGConfig()
        self._embedder: Optional[Embedder] = None
        self._vector_store: Optional[VectorStore] = None
        self._retriever: Optional[Retriever] = None
        self._bm25_documents: List[Dict] = []
        self._initialized = False
        # P8.R1: Reranker 单例(懒加载,enabled 时才真正加载模型)
        self._reranker: Optional[Reranker] = None

        # 索引统计
        self.stats = {
            "total_documents": 0,
            "last_index_time": None,
            "total_queries": 0,
            "avg_query_time_ms": 0,
        }

        # P5-H.C: 异步重建状态
        self._rebuild_state: Dict[str, Any] = {
            "state": "idle",  # idle | running | done | error
            "progress": 0,
            "total": 0,
            "message": "",
        }
        self._rebuild_lock = threading.Lock()
        # 初始化幂等锁:调度器启动线程与 GreenAgent 首次请求可能同时 initialize 同一单例
        self._init_lock = threading.Lock()
        self._index_lock = threading.RLock()
        self._last_retrieval: Dict[str, Any] = {}

    @property
    def is_enabled(self) -> bool:
        return self.config.enabled and self._initialized

    @property
    def reranker(self) -> Optional[Reranker]:
        """P8.R1: 获取 reranker(懒初始化,仅当 enabled 时)"""
        if not self.config.rerank_enabled:
            return None
        if self._reranker is None:
            self._reranker = get_reranker(
                RerankConfig(
                    enabled=True,
                    model_name=self.config.rerank_model,
                    top_k_input=self.config.rerank_top_k_input,
                    top_k_output=self.config.default_top_k,
                    use_fp16=self.config.rerank_use_fp16,
                )
            )
        return self._reranker

    def initialize(self, knowledge_base_path: str = None) -> bool:
        """
        初始化 RAG 引擎

        Args:
            knowledge_base_path: 知识库路径

        Returns:
            是否初始化成功
        """
        if not self.config.enabled:
            _logger.warning("RAG 功能已禁用")
            return False

        # 幂等 + 防并发:调度器启动线程与 GreenAgent 首次请求可能同时 initialize 同一单例
        if self._initialized:
            return True
        with self._init_lock:
            if self._initialized:
                return True
            return self._do_initialize(knowledge_base_path)

    def _do_initialize(self, knowledge_base_path: str = None) -> bool:
        """实际初始化逻辑(在 initialize 的锁保护下执行)"""
        try:
            print("🔧 初始化 RAG 引擎...")

            # 1. 初始化嵌入器
            print("   - 初始化嵌入器...")
            self._embedder = create_embedder(
                provider=self.config.provider, model_name=self.config.embedding_model
            )
            _ = self._embedder.dimension  # 触发模型加载

            # 2. 初始化向量存储
            print("   - 初始化向量存储...")
            self._vector_store = create_vector_store(
                store_type=self.config.vector_store_type,
                persist_directory=self.config.persist_directory,
                collection_name=self.config.collection_name,
            )

            # 3. 初始化检索器
            print("   - 初始化检索器...")
            if self.config.hybrid_search:
                self._retriever = HybridRetriever(
                    vector_store=self._vector_store,
                    embedder=self._embedder,
                    bm25_documents=self._bm25_documents,
                    semantic_weight=self.config.semantic_weight,
                )
            else:
                self._retriever = SemanticRetriever(
                    vector_store=self._vector_store,
                    embedder=self._embedder,
                    default_top_k=self.config.default_top_k,
                )

            # 4. 加载知识库
            if knowledge_base_path:
                self.load_knowledge_base(knowledge_base_path)

            self._initialized = True
            # A separate curator process can update Markdown while the server is
            # stopped. Reconcile source content against persisted vectors on startup.
            # Stored embeddings are reused for unchanged text / metadata-only fixes.
            if knowledge_base_path:
                self.upsert_documents([str(p) for p in Path(knowledge_base_path).rglob("*.md")],
                                      base_path=knowledge_base_path)
            print("[OK] RAG 引擎初始化完成")
            return True

        except Exception as e:
            self._initialized = False
            print(f"[ERR] RAG 引擎初始化失败: {e}")
            import traceback

            traceback.print_exc()
            return False

    def load_knowledge_base(
        self, base_path: str, categories: List[str] = None, force_reload: bool = False
    ) -> int:
        """
        加载知识库文档

        Args:
            base_path: 知识库根目录
            categories: 要加载的分类（如 ["basic", "policy", "guide"]）
            force_reload: 是否强制重新加载

        Returns:
            加载的文档数量
        """
        base_path = Path(base_path)
        if not base_path.exists():
            _logger.warning(f"知识库路径不存在: {base_path}")
            return 0

        # 检查是否已有索引
        existing_count = self._vector_store.count()
        if existing_count > 0 and not force_reload:
            print(f"[KB] 知识库已有 {existing_count} 条索引，跳过加载")
            # P6.S.21: 即使 ChromaDB 已有索引,也要填充 BM25 索引(原代码会跳过)
            # 否则 hybrid_search 实际退化为纯语义,无法区分相关/无关
            if self._retriever and isinstance(self._retriever, HybridRetriever):
                self._populate_bm25_only(base_path)
            return existing_count

        print(f"[KB] 开始加载知识库: {base_path}")
        documents = []

        # 扫描所有 markdown 文件
        for md_file in base_path.rglob("*.md"):
            if any(part.startswith("_") for part in md_file.relative_to(base_path).parts[:-1]):
                continue
            # 检查分类
            if categories:
                relative = md_file.relative_to(base_path)
                if len(relative.parts) > 1 and relative.parts[0] not in categories:
                    continue

            # 读取文档
            try:
                with open(md_file, "r", encoding="utf-8") as f:
                    content = f.read()

                # 分类存储路由：跳过抓取噪声首页，标记 storage_class
                from knowledge.storage_router import classify_document
                rel_posix = md_file.relative_to(base_path).as_posix()
                routing = classify_document(rel_posix, content)
                if routing.is_noisy_dump or not routing.store_in_vector:
                    continue

                # 解析 YAML front matter（如果有）
                metadata = normalize_document_metadata(self._parse_metadata(content), content)
                metadata["source_path"] = str(md_file.relative_to(base_path))
                metadata["source"] = metadata["source_path"]
                metadata["category"] = md_file.parent.name if len(md_file.parts) > 1 else "root"
                metadata["storage_class"] = routing.storage_class

                # 分块
                chunks = self._chunk_document(content, metadata)

                # 生成嵌入并添加
                for chunk in chunks:
                    doc = Document(
                        id=chunk["id"],
                        content=chunk["content"],
                        metadata=chunk["metadata"],
                        embedding=None,  # 稍后批量生成
                    )
                    documents.append(doc)

                    # BM25 用分块后的内容
                    self._bm25_documents.append(
                        {
                            "id": chunk["id"],
                            "content": chunk["content"],
                            "metadata": chunk["metadata"],
                        }
                    )

            except Exception as e:
                print(f"   [WARN]  读取失败 {md_file}: {e}")

        if not documents:
            print("   [WARN]  没有找到文档")
            return 0

        print(f"   📄 解析了 {len(documents)} 个文档块")

        # 批量生成嵌入
        print("   🔢 生成向量嵌入...")
        contents = [doc.content for doc in documents]
        embeddings = self._embedder.encode(contents)

        for i, doc in enumerate(documents):
            doc.embedding = embeddings[i]

        # 添加到向量存储
        print("   💾 存储到向量数据库...")
        self._vector_store.add(documents)

        # 更新 BM25 检索器
        if self._retriever and isinstance(self._retriever, HybridRetriever):
            self._retriever.update_bm25_documents(self._bm25_documents)

        # 更新统计
        self.stats["total_documents"] = self._vector_store.count()
        self.stats["last_index_time"] = time.strftime("%Y-%m-%d %H:%M:%S")

        print(f"   [OK] 知识库加载完成 ({self.stats['total_documents']} 个文档)")

        return self.stats["total_documents"]

    def _parse_metadata(self, content: str) -> Dict[str, Any]:
        """解析 YAML front matter"""
        metadata = {}
        if content.startswith("---"):
            try:
                import json
                import yaml
                loaded = yaml.safe_load(content.split("---", 2)[1])
                if isinstance(loaded, dict):
                    for key, value in loaded.items():
                        if value is None:
                            value = ""
                        elif hasattr(value, "isoformat"):
                            value = value.isoformat()
                        elif not isinstance(value, (str, int, float, bool)):
                            value = json.dumps(value, ensure_ascii=False)
                        metadata[str(key)] = value
                    return metadata
            except Exception:
                pass

        if content.startswith("---"):
            parts = content.split("---", 2)
            if len(parts) >= 3:
                yaml_content = parts[1]
                for line in yaml_content.strip().split("\n"):
                    if ":" in line:
                        key, value = line.split(":", 1)
                        metadata[key.strip()] = value.strip()

        return metadata

    def _chunk_document(
        self, content: str, metadata: Dict[str, Any], chunk_size: int = 1200, overlap: int = 150
    ) -> List[Dict]:
        """任务2: 二级分层切分 — MarkdownHeaderTextSplitter 绑标题层级
        + RecursiveCharacterTextSplitter 字符递归子块。

        优势(对比 P5 段落级切分):
        1. 标题层级(H1/H2/H3)写入 metadata,检索时按 region/heading 软重排
        2. 跨主题文档不再被粗暴切碎,语义边界完整
        3. 子块 1200 字符 + 150 overlap 平衡召回率与上下文

        Args:
            content: 原始 markdown 文本(含 front matter 也可)
            metadata: 文档级 metadata(source/category 等),会与 header 合并
            chunk_size: 字符递归子块目标大小(默认 1200)
            overlap: 字符递归子块重叠(默认 150)

        Returns:
            List[Dict],每个 {id, content, metadata(metadata 合并了 h1/h2/h3 标题)}
        """
        # 1) 移除 YAML front matter(避免污染切分)
        if content.startswith("---"):
            content = content.split("---", 2)[-1]
        content = content.strip()
        if not content:
            return []

        # A small, already-normalized section is exactly one chunk. Avoid a
        # heavyweight splitter import on a cold rebuild of short wiki notes.
        if len(content) < chunk_size:
            lines = content.split("\n")
            marker, _, heading = lines[0].partition(" ")
            if (marker in ("#", "##", "###") and heading and heading == heading.strip()
                    and all(line and line.isprintable() and line == line.strip() for line in lines)
                    and all(not line.startswith(("#", "`", "~")) for line in lines[1:])):
                return [{
                    "id": self._stable_chunk_id(metadata.get("source", "unknown"), 0),
                    "content": content,
                    "metadata": {**metadata, f"h{len(marker)}": heading},
                }]

        # 2) 兜底:导入失败或 markdown 极少时,退化到段落切分
        try:
            from langchain_text_splitters import (
                MarkdownHeaderTextSplitter,
                RecursiveCharacterTextSplitter,
            )
        except Exception as e:
            _logger.warning("[RAG] langchain_text_splitters 不可用,退化段落切分: %s", e)
            return self._chunk_document_fallback(content, metadata, chunk_size, overlap)

        # 3) 第一级:按 H1-H3 标题切分(保留语义边界)
        header_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=[
                ("#", "h1"),
                ("##", "h2"),
                ("###", "h3"),
            ],
            strip_headers=False,  # 保留标题文本,作为子块开头
        )
        try:
            md_header_splits = header_splitter.split_text(content)
        except Exception as e:
            _logger.warning("[RAG] MarkdownHeader 切分失败,退化段落: %s", e)
            return self._chunk_document_fallback(content, metadata, chunk_size, overlap)

        # 4) 第二级:对每个标题段做字符递归子切分
        char_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=overlap,
            separators=["\n\n", "\n", "。", "！", "？", "；", "，", "!", "?", ";", ",", " ", ""],
            length_function=len,
        )

        chunks: List[Dict] = []
        for header_doc in md_header_splits:
            # header_doc 是 langchain Document 对象,page_content + metadata
            section_text = header_doc.page_content
            header_meta = dict(header_doc.metadata or {})

            # 5) 用字符递归切分(段落优先 → 句号 → 字)
            try:
                sub_docs = char_splitter.split_text(section_text)
            except Exception as e:
                _logger.warning("[RAG] RecursiveCharacter 切分失败: %s", e)
                sub_docs = [section_text]

            for sub in sub_docs:
                sub = sub.strip()
                if not sub:
                    continue
                # 合并 metadata:文档级 + 标题级
                merged = metadata.copy()
                merged.update(header_meta)
                # 把 h1/h2/h3 加到 metadata 顶层,方便后续 region 软重排
                # (不修改 key 名,直接保留 langchain 返回的 h1/h2/h3)
                chunks.append(
                    {
                        "id": self._stable_chunk_id(metadata.get("source", "unknown"), len(chunks)),
                        "content": sub,
                        "metadata": merged,
                    }
                )

        if not chunks:
            # 兜底:整篇当成一块
            return self._chunk_document_fallback(content, metadata, chunk_size, overlap)
        return chunks

    def _chunk_document_fallback(
        self,
        content: str,
        metadata: Dict[str, Any],
        chunk_size: int,
        overlap: int,
    ) -> List[Dict]:
        """Bounded fallback, including long paragraphs and overlap from the prior block."""
        chunks = []
        overlap = min(max(0, overlap), max(0, chunk_size - 1))
        start = 0
        while start < len(content):
            end = min(start + chunk_size, len(content))
            if end < len(content):
                boundary = max(content.rfind("\n\n", start, end), content.rfind("。", start, end))
                if boundary > start + chunk_size // 2:
                    end = boundary + (1 if content[boundary] == "。" else 2)
            text = content[start:end].strip()
            if text:
                chunks.append({"id": self._stable_chunk_id(metadata.get("source", "unknown"), len(chunks)),
                               "content": text, "metadata": metadata.copy()})
            if end == len(content):
                break
            start = max(start + 1, end - overlap)
        return chunks

    @staticmethod
    def _stable_chunk_id(source: str, index: int) -> str:
        """稳定 chunk id:同一 (source, index) 永远得到同一 id

        修复:ChromaDB 与 BM25 双索引必须用相同 id,否则 HybridRetriever
        按 id 合并时同一文档被拆成两条(各得一半分)。uuid4 每次不同,
        导致"已有索引"路径(_populate_bm25_only 重新切块)与 Chroma 的 id 对不上。
        """
        raw = f"{source}::{index}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]

    def retrieve(
        self, query: str, top_k: int = None, filter_metadata: Dict[str, Any] = None
    ) -> List[RetrievalResult]:
        """
        检索相关文档

        P6.S.9: 二段式召回
        1. 初始: 取 top_k * multiplier 候选(默认 20) → 保留高分候选
        2. 后置: 严格 score >= post_filter_threshold(默认 0.005)兜底
        3. rerank: 若 retriever 配了 reranker,精排
        4. 截断: 返回 top_k

        Args:
            query: 查询文本
            top_k: 返回数量
            filter_metadata: 元数据过滤

        Returns:
            检索结果列表
        """
        if not self.is_enabled:
            return []

        start_time = time.time()
        top_k = top_k or self.config.default_top_k
        initial_top_k = top_k * self.config.initial_fetch_multiplier

        # Wave 1 (D3-A): 10-minute in-memory TTL cache for identical read-only queries (zero ranking/weight change)
        _cache_key = None
        try:
            _cache_key = (str(query or "").strip(), int(top_k), json.dumps(filter_metadata or {}, sort_keys=True, ensure_ascii=False))
        except Exception:
            _cache_key = None
        if not hasattr(self, "_retrieve_cache"):
            self._retrieve_cache = {}
        if _cache_key and _cache_key in self._retrieve_cache:
            _c_ts, _c_res = self._retrieve_cache[_cache_key]
            if (start_time - _c_ts) <= 600.0:
                return list(_c_res)
            self._retrieve_cache.pop(_cache_key, None)

        # 第一阶段: 初筛(放宽,召回率高)
        results = self._retriever.retrieve(
            query=query,
            top_k=initial_top_k,
            filter_metadata=filter_metadata,
            min_score=self.config.min_similarity,
        )
        candidate_count = len(results)
        rerank_applied = False

        # 第二阶段: P8.R1 BGE-reranker 精排(已预热就绪时执行; Wave 1 D3-A: 8s 软超时保护避免 42s 阻塞主链路)
        rerank_ms = 0.0
        engine_reranker = self.reranker
        if results and engine_reranker and engine_reranker.enabled:
            _r_loaded = False
            try:
                _r_loaded = bool(
                    getattr(engine_reranker, "is_loaded", False)
                    or (engine_reranker.get_stats().get("is_loaded") if callable(getattr(engine_reranker, "get_stats", None)) else False)
                )
            except Exception:
                _r_loaded = False
            if _r_loaded:
                _t_rr = time.time()
                try:
                    from concurrent.futures import ThreadPoolExecutor, TimeoutError as _FutTimeout
                    calls_before = engine_reranker.stats.get("total_calls", 0)
                    _rr_timeout = float(os.getenv("RAG_RERANK_SOFT_TIMEOUT_SECONDS", "8.0"))
                    _ex = ThreadPoolExecutor(max_workers=1)
                    _fut = _ex.submit(engine_reranker.rerank, query, list(results), top_k=len(results))
                    try:
                        results = _fut.result(timeout=max(0.5, _rr_timeout))
                        rerank_applied = engine_reranker.stats.get("total_calls", 0) > calls_before
                    except _FutTimeout:
                        _logger.warning("[RAG] rerank 超过 %.1fs 软超时,降级回退三路 RRF 原序", _rr_timeout)
                    finally:
                        _ex.shutdown(wait=False, cancel_futures=True)
                except Exception as e:
                    _logger.warning("[RAG] rerank 失败,回退原序: %s", e)
                rerank_ms = round((time.time() - _t_rr) * 1000, 1)
            else:
                _logger.debug("[RAG] reranker 未预热,跳过同步冷加载直接采用三路 RRF + 权威层级排序")
        elif results and getattr(self._retriever, "reranker", None):
            try:
                results = self._retriever.reranker.rerank(query, results)
            except Exception as e:
                _logger.warning("[RAG] retriever rerank 失败,回退原序: %s", e)

        # 第三阶段: 后置兜底过滤
        # P6.S.9: 用绝对下界 + 相对下界组合(适应不同评分尺度)
        #   - 绝对下界 (post_filter_threshold): 0.005,仅挡完全不相关
        #   - 相对下界: max_score * relative_threshold_ratio(默认 0.3),砍掉与最相关文档差距太大的
        # 注: MiniLM + ChromaDB 1/(1+d²) 真实召回分常在 0.01-0.04,
        #     单纯 0.5/0.1 绝对阈值会砍光真实召回,所以两者取大
        abs_threshold = self.config.post_filter_threshold
        before_count = len(results)
        if results:
            max_score = max(r.score for r in results)
            # 关键:abs_threshold 应是绝对下界(很低的最小值),不是主要过滤
            # max(abs, max*ratio) → 真实召回 max=0.02 → 阈值 0.006 → 5 个全过
            rel_threshold = max(abs_threshold, max_score * self.config.relative_threshold_ratio)
        else:
            rel_threshold = abs_threshold
        results = [r for r in results if r.score >= rel_threshold]
        dropped = before_count - len(results)
        if dropped:
            import logging

            logging.getLogger(__name__).debug(
                "[RAG] post_filter dropped=%d/%d (abs=%.4f rel=%.4f query='%s')",
                dropped,
                before_count,
                abs_threshold,
                rel_threshold,
                query[:50],
            )

        # 第四阶段: 截断到 top_k
        results = results[:top_k]
        self._last_retrieval = {
            "requested_top_k": top_k,
            "hybrid_candidates_requested": initial_top_k,
            "semantic_top_k": initial_top_k,
            "vector_pool_top_k": initial_top_k * 2,
            "keyword_top_k": initial_top_k if self.config.hybrid_search else 0,
            "candidate_count": candidate_count,
            "rerank_applied": rerank_applied,
            "rerank_ms": rerank_ms,
            "fusion_mode": getattr(self._retriever, "fusion_mode", "rrf"),
            "post_filter_count": before_count - dropped,
            "returned_count": len(results),
        }

        # 更新统计
        self.stats["total_queries"] += 1
        elapsed = (time.time() - start_time) * 1000
        total_time = self.stats["avg_query_time_ms"] * (self.stats["total_queries"] - 1)
        self.stats["avg_query_time_ms"] = (total_time + elapsed) / self.stats["total_queries"]

        if _cache_key is not None and results:
            if len(self._retrieve_cache) >= 128:
                self._retrieve_cache.pop(next(iter(self._retrieve_cache)))
            self._retrieve_cache[_cache_key] = (time.time(), list(results))

        return results

    def get_context_for_generation(
        self, query: str, top_k: int = 3, include_metadata: bool = True
    ) -> str:
        """
        获取用于生成的上下文

        Args:
            query: 查询
            top_k: 使用的上下文块数量
            include_metadata: 是否包含元数据

        Returns:
            格式化的上下文字符串
        """
        results = self.retrieve(query, top_k=top_k)

        if not results:
            return ""

        context_parts = []
        for i, result in enumerate(results, 1):
            body = (
                result.get_evidence_window(query, max_length=560)
                if callable(getattr(result, "get_evidence_window", None))
                else result.get_summary()
            )
            part = f"[来源 {i}]: {body}"
            if include_metadata and result.metadata:
                source = result.metadata.get("source", "")
                category = result.metadata.get("category", "")
                if source:
                    part += f"\n    (来源: {source})"
            context_parts.append(part)

        return "\n\n".join(context_parts)

    def get_retrieval_info(self, query: str, top_k: int = 5) -> Dict[str, Any]:
        """获取检索信息（用于调试和展示）"""
        results = self.retrieve(query, top_k=top_k)

        return {
            "query": query,
            "results": [
                {
                    "id": r.id,
                    "content_preview": r.get_summary(100),
                    "metadata": r.metadata,
                    "score": round(r.score, 4),
                }
                for r in results
            ],
            "total_results": len(results),
            "stats": self.stats,
        }

    def add_document(self, content: str, metadata: Dict[str, Any] = None) -> bool:
        """添加单个文档"""
        if not self.is_enabled:
            return False

        try:
            metadata = metadata or {}
            doc_id = str(uuid.uuid4())

            embedding = self._embedder.encode(content)

            doc = Document(id=doc_id, content=content, metadata=metadata, embedding=embedding)

            self._vector_store.add([doc])

            # BM25
            self._bm25_documents.append({"id": doc_id, "content": content, "metadata": metadata})

            if isinstance(self._retriever, HybridRetriever):
                self._retriever.update_bm25_documents(self._bm25_documents)

            self.stats["total_documents"] = self._vector_store.count()
            return True

        except Exception as e:
            print(f"[ERR] 添加文档失败: {e}")
            return False

    def _populate_bm25_only(self, base_path: "Path") -> int:
        """P6.S.21: 仅填充 BM25 索引(跳过 embedding 生成,快)

        ChromaDB 已有索引时调用此方法,避免 hybrid_search 退化为纯语义
        """
        from rag.retriever import HybridRetriever

        base_path = Path(base_path)
        # 重新切块前清空,避免重复 populate 导致 BM25 文档翻倍(与 Chroma 的 id 才对得上)
        self._bm25_documents.clear()
        documents = []
        for md_file in base_path.rglob("*.md"):
            if any(part.startswith("_") for part in md_file.relative_to(base_path).parts[:-1]):
                continue
            try:
                with open(md_file, "r", encoding="utf-8") as f:
                    content = f.read()
                from knowledge.storage_router import classify_document
                rel_posix = md_file.relative_to(base_path).as_posix()
                routing = classify_document(rel_posix, content)
                if routing.is_noisy_dump or not routing.store_in_vector:
                    continue
                metadata = normalize_document_metadata(self._parse_metadata(content), content)
                metadata["source_path"] = str(md_file.relative_to(base_path))
                metadata["source"] = metadata["source_path"]
                metadata["category"] = md_file.parent.name if len(md_file.parts) > 1 else "root"
                metadata["storage_class"] = routing.storage_class
                chunks = self._chunk_document(content, metadata)
                for chunk in chunks:
                    self._bm25_documents.append(
                        {
                            "id": chunk["id"],
                            "content": chunk["content"],
                            "metadata": chunk["metadata"],
                        }
                    )
                    documents.append(chunk)
            except Exception as e:
                _logger.debug("[P6.S.21] BM25 populate skip %s: %s", md_file, e)
        if self._retriever and isinstance(self._retriever, HybridRetriever):
            self._retriever.update_bm25_documents(self._bm25_documents)
        print(f"[KB] BM25 索引填充: {len(documents)} 个 chunks")
        return len(documents)

    def rebuild_index(self, knowledge_base_path: str) -> int:
        """重建索引(同步)"""
        with self._index_lock:
            print("🔄 重建知识库索引...")
            self._vector_store.clear()
            self._bm25_documents.clear()
            return self.load_knowledge_base(knowledge_base_path, force_reload=True)

    # ------------------------------------------------------------------
    # P5-H.C: 异步重建 + 进度查询
    # ------------------------------------------------------------------
    def rebuild_index_async(self, knowledge_base_path: str) -> Dict[str, Any]:
        """启动后台重建任务(立刻返回)

        前端可调 GET /api/rag/status 查 {state, progress, total, message}
        若已有任务在跑,返回当前状态而非排队第二次。
        """
        with self._rebuild_lock:
            if self._rebuild_state.get("state") == "running":
                return dict(self._rebuild_state)

            self._rebuild_state = {
                "state": "running",
                "progress": 0,
                "total": 0,
                "message": "starting",
                "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

        def _worker():
            try:
                self._update_rebuild_state(message="clearing index", progress=5)
                self._update_rebuild_state(message="loading knowledge base", progress=10)
                count = self.rebuild_index(knowledge_base_path)
                self._update_rebuild_state(
                    state="done",
                    progress=100,
                    total=count,
                    message=f"完成,共 {count} 个文档块",
                )
            except Exception as e:
                _logger.exception("[RAG] 异步重建失败: %s", e)
                self._update_rebuild_state(state="error", message=str(e))

        t = threading.Thread(target=_worker, name="rag-rebuild", daemon=True)
        t.start()
        return dict(self._rebuild_state)

    def _update_rebuild_state(self, **kwargs) -> None:
        with self._rebuild_lock:
            self._rebuild_state.update(kwargs)

    def get_rebuild_status(self) -> Dict[str, Any]:
        """P5-H.C: 查异步重建进度"""
        with self._rebuild_lock:
            return dict(self._rebuild_state)

    # ------------------------------------------------------------------
    # P5-H.E: 增量 upsert API
    # ------------------------------------------------------------------
    def add_documents(self, paths: List[str], base_path: Optional[str] = None) -> int:
        """增量加入指定 markdown 文件(不重建全量)

        查重:同一 source(文件)已在索引中时跳过;chunk 级再按稳定 id
        过滤,避免重复添加同一文件导致无限追加 / ChromaDB 重复 id 报错。

        Args:
            paths: 要加入的 markdown 路径列表(绝对或相对 base_path)
            base_path: 用于计算 metadata.source 的根目录;不传则用 path.parent
        Returns:
            实际加入的文档块数
        """
        if not self.is_enabled:
            return 0

        base = Path(base_path) if base_path else None
        # 按 source 去重:已在索引中的文件直接跳过
        existing_sources = {
            self._norm_source(d.get("metadata", {}).get("source", ""))
            for d in self._bm25_documents
        }
        documents: List[Document] = []
        bm25_new: List[Dict] = []

        for p in paths:
            md_file = Path(p)
            if not md_file.exists() or md_file.suffix.lower() != ".md":
                _logger.warning("[RAG] add_documents 跳过(不存在或非 md): %s", md_file)
                continue
            if any(part in {"_quarantine", "_versions"} for part in md_file.parts):
                _logger.info("[RAG] add_documents 跳过隔离/内部目录: %s", md_file)
                continue
            guard_base = base or md_file.parent
            try:
                relative = md_file.resolve().relative_to(guard_base.resolve())
                if any(part.startswith("_") for part in relative.parts[:-1]):
                    _logger.info("[RAG] add_documents 跳过隔离/内部目录: %s", md_file)
                    continue
            except ValueError:
                pass
            try:
                content = md_file.read_text(encoding="utf-8")
                metadata = normalize_document_metadata(self._parse_metadata(content), content)
                metadata["source_path"] = str(md_file.relative_to(base)) if base else str(md_file.name)
                metadata["source"] = metadata["source_path"]
                metadata["category"] = md_file.parent.name if md_file.parent else "root"
                if self._norm_source(metadata["source"]) in existing_sources:
                    _logger.info(
                        "[RAG] add_documents 跳过(该 source 已在索引中): %s",
                        metadata["source"],
                    )
                    continue
                for chunk in self._chunk_document(content, metadata):
                    documents.append(
                        Document(
                            id=chunk["id"],
                            content=chunk["content"],
                            metadata=chunk["metadata"],
                            embedding=None,
                        )
                    )
                    bm25_new.append(
                        {
                            "id": chunk["id"],
                            "content": chunk["content"],
                            "metadata": chunk["metadata"],
                        }
                    )
            except Exception as e:
                _logger.warning("[RAG] add_documents 读失败 %s: %s", md_file, e)

        if not documents:
            return 0

        # chunk 级兜底查重:即便 BM25 列表为空(如刚重启未 populate),
        # 也不对 ChromaDB 里已有的稳定 id 重复添加
        get_existing = getattr(self._vector_store, "get_existing_ids", None)
        if get_existing is not None:
            try:
                existing_ids = set(get_existing([d.id for d in documents]))
            except Exception:
                existing_ids = set()
            if existing_ids:
                keep = [i for i, d in enumerate(documents) if d.id not in existing_ids]
                documents = [documents[i] for i in keep]
                bm25_new = [bm25_new[i] for i in keep]
                _logger.info("[RAG] add_documents 过滤 %d 个已存在的 chunk", len(existing_ids))

        if not documents:
            return 0

        contents = [d.content for d in documents]
        embeddings = self._embedder.encode(contents)
        for i, d in enumerate(documents):
            d.embedding = embeddings[i]

        self._vector_store.add(documents)
        self._bm25_documents.extend(bm25_new)

        if isinstance(self._retriever, HybridRetriever):
            self._retriever.update_bm25_documents(self._bm25_documents)

        self.stats["total_documents"] = self._vector_store.count()
        self.stats["last_index_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        return len(documents)

    def upsert_documents(self, paths: List[str], base_path: Optional[str] = None) -> int:
        """Replace changed sources in both indexes and delete removed trailing chunks.

        Embeddings are prepared before removing old records. An unchanged document
        does not run embedding again; immutable version/quarantine files stay excluded.
        """
        if not self.is_enabled:
            return 0
        changed = 0
        with self._index_lock:
            for value in dict.fromkeys(paths):
                file = Path(value)
                base = Path(base_path) if base_path else file.parent
                if not file.is_absolute():
                    file = base / file
                try:
                    relative = file.resolve().relative_to(base.resolve())
                    if file.suffix.lower() != ".md" or any(p.startswith("_") for p in relative.parts[:-1]):
                        continue
                    content = file.read_text(encoding="utf-8")
                    source = str(relative)
                    # Enforce storage_router noise guard on ALL vector upsert paths & prune noisy chunks
                    _routing = None
                    try:
                        from knowledge.storage_router import classify_document
                        _routing = classify_document(source, content)
                    except Exception:
                        _routing = None
                    if _routing is not None and _routing.is_noisy_dump:
                        stale_noisy_ids = set()
                        get_ids = getattr(self._vector_store, "get_ids_by_source", None)
                        if get_ids:
                            stale_noisy_ids.update(get_ids(source))
                        if stale_noisy_ids:
                            self._vector_store.delete(list(stale_noisy_ids))
                        self._bm25_documents = [
                            d for d in self._bm25_documents
                            if str(d.get("metadata", {}).get("source", "")).replace("\\", "/") != source.replace("\\", "/")
                        ]
                        continue
                    old = [d for d in self._bm25_documents if str(d.get("metadata", {}).get("source", "")).replace("\\", "/") == source.replace("\\", "/")]
                    get_records = getattr(self._vector_store, "get_records_by_source", None)
                    if get_records:
                        old = get_records(source)
                    metadata = normalize_document_metadata(self._parse_metadata(content), content)
                    metadata.update(source_path=source, source=source, category=file.parent.name,
                                    index_content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest())
                    if _routing is not None:
                        metadata.setdefault("storage_class", _routing.storage_class)
                        metadata.setdefault("authority_tier", _routing.authority_tier)
                    chunks = self._chunk_document(content, metadata)
                    def signature(doc):
                        return (doc["id"], doc["content"], {k: v for k, v in doc["metadata"].items() if k != "index_content_hash"})
                    if old and sorted(map(signature, old), key=lambda d: d[0]) == sorted(map(signature, chunks), key=lambda d: d[0]):
                        continue
                    previous = {d["id"]: d for d in old}
                    needs_embedding = [d for d in chunks if d["id"] not in previous or previous[d["id"]]["content"] != d["content"] or previous[d["id"]].get("embedding") is None]
                    embeddings = self._embedder.encode([d["content"] for d in needs_embedding]) if needs_embedding else []
                    encoded = {d["id"]: embeddings[i] for i, d in enumerate(needs_embedding)}
                    documents = [Document(d["id"], d["content"], d["metadata"], encoded[d["id"]] if d["id"] in encoded else previous[d["id"]]["embedding"]) for d in chunks]
                    old_ids = {d["id"] for d in old}
                    get_ids = getattr(self._vector_store, "get_ids_by_source", None)
                    if get_ids:
                        old_ids.update(get_ids(source))
                    if documents:
                        upsert = getattr(self._vector_store, "upsert", None)
                        if upsert:
                            upsert(documents)
                        else:
                            if old_ids:
                                self._vector_store.delete(list(old_ids))
                            self._vector_store.add(documents)
                    stale_ids = old_ids - {d.id for d in documents}
                    if stale_ids:
                        self._vector_store.delete(list(stale_ids))
                    self._bm25_documents = [d for d in self._bm25_documents if str(d.get("metadata", {}).get("source", "")).replace("\\", "/") != source.replace("\\", "/")] + chunks
                    changed += len(chunks)
                except Exception as error:
                    _logger.exception("[RAG] 增量替换失败 %s: %s", file, error)
                    raise
            if isinstance(self._retriever, HybridRetriever):
                self._retriever.update_bm25_documents(self._bm25_documents)
            self.stats["total_documents"] = self._vector_store.count()
            if changed:
                self.stats["last_index_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        return changed

    def delete_documents(self, sources: List[str]) -> int:
        """按 metadata.source(文件名或相对路径)删除该文档的所有 chunk

        Returns:
            实际删除的 chunk 数(粗略估计,删除前后 count 差)
        """
        if not self.is_enabled:
            return 0

        before = self._vector_store.count()

        # 收集所有匹配 source 的 chunk id(BM25 / ChromaDB 都需要)
        norm_sources = {self._norm_source(s) for s in sources}
        ids_to_delete: List[str] = []
        remaining_bm25: List[Dict] = []
        for d in self._bm25_documents:
            doc_src = self._norm_source(d.get("metadata", {}).get("source", ""))
            if doc_src in norm_sources:
                ids_to_delete.append(d["id"])
            else:
                remaining_bm25.append(d)

        if ids_to_delete:
            self._vector_store.delete(ids_to_delete)
        self._bm25_documents = remaining_bm25

        if isinstance(self._retriever, HybridRetriever):
            self._retriever.update_bm25_documents(self._bm25_documents)

        after = self._vector_store.count()
        self.stats["total_documents"] = after
        return max(before - after, len(ids_to_delete))

    @staticmethod
    def _norm_source(s: str) -> str:
        """规范化 source 路径用于比较(统一分隔符 + 取文件名)"""
        if not s:
            return ""
        s = s.replace("\\", "/").strip()
        # 允许传 "xxx.md" 或 "policy/xxx.md" 或 stem "xxx" 三种形式
        # 统一比较 stem
        name = s.split("/")[-1]
        if name.endswith(".md"):
            name = name[:-3]
        return name

    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        stats = {
            **self.stats,
            "vector_store_count": self._vector_store.count() if self._vector_store else 0,
            "bm25_doc_count": len(self._bm25_documents),
            "is_enabled": self.is_enabled,
            "config": {
                "provider": self.config.provider,
                "embedding_model": self.config.embedding_model,
                "vector_store_type": self.config.vector_store_type,
                "hybrid_search": self.config.hybrid_search,
                "rerank_enabled": self.config.rerank_enabled,
                "rerank_model": self.config.rerank_model,
            },
        }
        vector_count = stats["vector_store_count"]
        stats["unique_chunk_count"] = vector_count
        stats["total_documents"] = vector_count
        stats["document_file_count"] = len({d.get("metadata", {}).get("source", "") for d in self._bm25_documents})
        stats["embedding"] = {"model": self.config.embedding_model,
                              "dimension": getattr(self._embedder, "_dimension", None),
                              "fallback": bool(getattr(self._embedder, "_use_fallback", False))}
        stats["retrieval_pipeline"] = {
            "hybrid": self.config.hybrid_search,
            "default_final_top_k": self.config.default_top_k,
            "candidate_multiplier": self.config.initial_fetch_multiplier,
            "default_semantic_top_k": self.config.default_top_k * self.config.initial_fetch_multiplier,
            "default_vector_pool_top_k": self.config.default_top_k * self.config.initial_fetch_multiplier * 2,
            "default_keyword_top_k": self.config.default_top_k * self.config.initial_fetch_multiplier if self.config.hybrid_search else 0,
            "default_rerank_candidates": self.config.default_top_k * self.config.initial_fetch_multiplier,
            "fusion": getattr(self._retriever, "fusion_mode", "rrf") if self._retriever else "rrf",
            "semantic_weight": self.config.semantic_weight,
            "bm25_weight": 1 - self.config.semantic_weight,
            "chunking": {"strategy": "markdown_headers_then_recursive", "size_chars": 1200, "overlap_chars": 150},
            "rerank_model": self.config.rerank_model,
            "rerank_status": "disabled" if not self.config.rerank_enabled else "not_attempted",
        }
        stats["last_retrieval"] = getattr(self, "_last_retrieval", {})
        # P8.R1: 包含 reranker 统计
        if self._reranker:
            stats["reranker"] = self._reranker.get_stats()
            r = stats["reranker"]
            stats["retrieval_pipeline"]["rerank_status"] = "loaded" if r["is_loaded"] else ("fallback" if r["load_error"] else "not_attempted")
        return stats


def create_rag_engine(config: RAGConfig = None) -> RAGEngine:
    """工厂函数：创建 RAG 引擎"""
    return RAGEngine(config)


# P4-E.1: RAGEngine 单例(双检锁),供 RAG 订阅者直接调用
_rag_engine_instance: Optional["RAGEngine"] = None
_rag_engine_lock = threading.Lock()


def _default_rag_config() -> RAGConfig:
    """单例默认配置:与聊天引擎同一 collection + P6.S.9 调参

    修复:聊天(agent.core)与调度/订阅者必须共用同一个引擎实例和
    同一个 collection,否则政策更新重建的是单例,聊天用的实例永不重建。
    """
    import os
    return RAGConfig(
        enabled=True,
        provider="sentence-transformers",
        embedding_model=os.environ.get("EMBEDDING_MODEL", "paraphrase-multilingual-MiniLM-L12-v2").strip() or "paraphrase-multilingual-MiniLM-L12-v2",
        vector_store_type="chroma",
        persist_directory=str(VECTOR_DB_DIR),
        collection_name=os.environ.get("RAG_COLLECTION", "green_agent_knowledge").strip() or "green_agent_knowledge",
        default_top_k=5,
        # P6.S.9 + RRF 兼容: 预过滤 + 后置 score>=0.005 兜底
        min_similarity=0.05,
        hybrid_search=True,
        semantic_weight=0.6,
        post_filter_threshold=0.005,
        initial_fetch_multiplier=4,
    )


def get_rag_engine(config: RAGConfig = None) -> RAGEngine:
    """获取 RAG 引擎单例(P4-E.1)

    首次调用时若传 config,则用该 config;否则用 _default_rag_config()
    (统一 collection=green_agent_knowledge + 生产调参)。之后忽略 config。
    """
    global _rag_engine_instance
    if _rag_engine_instance is None:
        with _rag_engine_lock:
            if _rag_engine_instance is None:
                _rag_engine_instance = RAGEngine(config or _default_rag_config())
    return _rag_engine_instance


def reset_rag_engine() -> None:
    """重置单例(测试用)"""
    global _rag_engine_instance
    with _rag_engine_lock:
        _rag_engine_instance = None
