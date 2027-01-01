"""
APScheduler 集成
启动后台调度器,管理每日定时任务:
- 02:00 全量增量知识/政策
- 03:00 长期记忆衰减
- 每小时 短→长 整合 (P5-F)
- 每 6 小时 短期记忆 TTL 清理
- 每 4 小时 工作记忆 heartbeat (P4-H)
- 启动时 后台异步 RAG 重建 (P5-F,避免阻塞)
"""

from __future__ import annotations

import logging
import threading
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)

_scheduler: Optional[BackgroundScheduler] = None
_lock = threading.Lock()


def _profile_wiki_maintenance() -> None:
    """Check links, evidence and manual proposals; never turns prose into facts."""
    try:
        from user_profile.wiki_store import get_wiki_store
        store = get_wiki_store()
        if store is not None:
            store.refresh_all()
            result = store.lint()
            logger.info('profile_wiki_maintenance: checked=%s issues=%s',
                        result.get('checked_pages', 0), len(result.get('issues') or []))
    except Exception as error:
        logger.warning('profile_wiki_maintenance_failed: %s', type(error).__name__)


def _daily_kb_update() -> None:
    """每日 02:00:全量增量知识/政策更新,触发 KNOWLEDGE_UPDATED 事件 → RAG 重建

    修复: 调 KnowledgeUpdater.check_updates() 返回 List[UpdateResult] 后,
    再传 process_updates(results)。原代码无参调用 process_updates() 触发
    TypeError,日 KB 更新静默失败(P5 遗留 bug)。
    """
    try:
        from knowledge.updater import KnowledgeUpdater
        from paths import KNOWLEDGE_BASE_DIR

        updater = KnowledgeUpdater(knowledge_base_path=str(KNOWLEDGE_BASE_DIR))
        results = updater.check_updates()  # 先 check
        count = updater.process_updates(results)  # 再 process(用 check 的结果)
        logger.info("[Scheduler] 每日知识更新完成,新增 %d 项", count)
    except Exception as e:
        logger.exception("[Scheduler] 每日知识更新失败: %s", e)
    try:
        from policy.updater import PolicyUpdater
        report = PolicyUpdater().check_updates()
        logger.info("[Scheduler] 每日政策/新闻增量完成: %s", report)
    except Exception as e:
        logger.exception("[Scheduler] 每日政策/新闻增量失败: %s", e)


def _weekly_kb_refresh() -> None:
    """Sunday 04:00 Shanghai: reconcile curated feeds and rebuild all local Markdown."""
    try:
        from policy.updater import PolicyUpdater
        from knowledge.updater import KnowledgeUpdater
        from paths import KNOWLEDGE_BASE_DIR
        from rag.rag_engine import get_rag_engine

        report = PolicyUpdater().check_updates(force=True)
        # Common knowledge is still checked only when its monthly interval is due.
        updater = KnowledgeUpdater(knowledge_base_path=str(KNOWLEDGE_BASE_DIR))
        updater.process_updates(updater.check_updates())
        engine = get_rag_engine()
        if engine and engine.is_enabled:
            state = engine.rebuild_index_async(str(KNOWLEDGE_BASE_DIR))
            logger.info("[Scheduler] 每周全量索引重建已启动: %s; 政策: %s", state, report)
    except Exception as e:
        logger.exception("[Scheduler] 每周知识库校验/重建失败: %s", e)


def _ocr_incremental_job() -> None:
    """P9.OCR:每日 02:30 — 轻量级 OCR 增量触发

    只对 PDF / 图片源跑 OCR(knowledge.updater.process_pending_ocr),
    不影响 _daily_kb_update 的现有断言(test_scheduler 期望的 job id 不变)。
    失败不阻塞下一次调度。
    """
    try:
        from knowledge.updater import KnowledgeUpdater

        updater = KnowledgeUpdater()
        n = updater.process_pending_ocr()
        logger.info("[Scheduler] 增量 OCR 完成,处理 %d 个 PDF/图片源", n)
    except Exception as e:
        logger.exception("[Scheduler] 增量 OCR 失败: %s", e)


def _memory_decay() -> None:
    """每日 03:00:长期记忆 importance 衰减(半衰期 30 天)"""
    try:
        from memory.long_term import LongTermMemory

        ltm = LongTermMemory()
        affected = ltm.decay_importance(half_life_days=30)
        logger.info("[Scheduler] 记忆衰减完成,影响 %d 条", affected)
    except Exception as e:
        logger.exception("[Scheduler] 记忆衰减失败: %s", e)


_LAST_CONSOLIDATED_COUNTS: dict[str, int] = {}


def _consolidate_short_to_long() -> None:
    """P5-F + Codex Phase 1/2: 仅对有新消息增长的脏会话执行短→长整合与全局摘要刷新"""
    try:
        from memory.short_term import get_short_term_memory
        from memory.consolidation import get_consolidator

        stm = get_short_term_memory()
        consolidator = get_consolidator()
        total = 0
        dirty_users: set[str] = set()
        for cid, meta in list(stm.metadata.items()):
            uid = meta.get("user_id") if isinstance(meta, dict) else None
            if not uid:
                continue
            msg_count = int(meta.get("message_count", 0) or 0)
            prev_count = _LAST_CONSOLIDATED_COUNTS.get(cid)
            _LAST_CONSOLIDATED_COUNTS[cid] = msg_count
            if prev_count is None or msg_count <= prev_count:
                continue
            from memory.codex_memory import can_write_memory
            if not can_write_memory(uid):
                continue
            consolidator.set_message_count(cid, count=msg_count)
            n = consolidator.consolidate(uid, cid)
            total += n
            dirty_users.add(str(uid))
        # Trigger Codex Phase-2 global summary consolidation for dirty users (non-blocking)
        if dirty_users:
            try:
                from memory.codex_memory import get_codex_memory_service
                svc = get_codex_memory_service()
                for uid in dirty_users:
                    svc.consolidate_user_global(uid, allow_llm=False)
            except Exception as codex_err:
                logger.debug("[Scheduler] Codex 全局巩固跳过: %s", type(codex_err).__name__)
        logger.info("[Scheduler] 短→长整合完成,脏用户 %d,共晋升 %d 条", len(dirty_users), total)
    except Exception as e:
        logger.exception("[Scheduler] 短→长整合失败: %s", e)


def _short_term_cleanup() -> None:
    """每 6 小时:短期记忆 TTL 清理"""
    try:
        from memory.short_term import get_short_term_memory

        stm = get_short_term_memory()
        removed = stm.cleanup_expired()
        logger.info("[Scheduler] 短期记忆清理完成,删除 %d 条会话", removed)
    except Exception as e:
        logger.exception("[Scheduler] 短期记忆清理失败: %s", e)


def _working_memory_heartbeat() -> None:
    """P4-H:每 4 小时:工作记忆 heartbeat(OpenClaw 风格)

    1) 清理过期 key(超过 24h 未访问且 importance < 0.8)
    2) 把高 importance (≥0.7) 的 key 晋升到长期记忆
    3) 写盘 JSON 快照
    """
    try:
        from memory.working import get_working_memory, WORKSPACE_TTL_HOURS
        from memory.memory_agent import promote_working_to_long_term

        wm = get_working_memory()
        # 1) 清理过期
        removed = wm.cleanup_expired(ttl_hours=WORKSPACE_TTL_HOURS)
        # 2) 晋升:遍历每个用户,挑高 importance 的 key
        promoted = 0
        for uid in wm.list_users():
            for k in wm.keys(uid):
                if promote_working_to_long_term(uid, k, importance_threshold=0.7):
                    promoted += 1
                    wm.delete(uid, k, agent_name="heartbeat")
        # 3) 写盘
        for uid in wm.list_users():
            wm._save_snapshot(uid)
        logger.info(
            "[Scheduler] 工作记忆 heartbeat 完成, 清理 %d 过期, 晋升 %d 长期",
            removed,
            promoted,
        )
    except Exception as e:
        logger.exception("[Scheduler] 工作记忆 heartbeat 失败: %s", e)


def _mine_failures_job() -> None:
    """每 5 小时:拉最近对话 + 反馈,挖掘失败点落盘 failure_report.json。

    只读、确定性:失败不阻塞主路径,也不影响其它调度任务。
    报告供 Claude 定时审阅 → 复现 → 补测例 → 修复。
    """
    try:
        from observability.failure_miner import run_and_write
        report = run_and_write(hours=5)
        logger.info("[Scheduler] 失败点挖掘完成, findings=%d", report.get("findings_count", 0))
    except Exception as e:
        logger.warning("[Scheduler] 失败点挖掘失败: %s", type(e).__name__)


def _agent_caretaker_job() -> None:
    """Collect structured faults into the private, deduplicated repair queue."""
    try:
        from observability.agent_caretaker import AgentCaretaker
        result = AgentCaretaker().scan()
        log = logger.info if result["coverage"] == "complete" else logger.warning
        log("[Scheduler] Agent 管家巡检: coverage=%s new_events=%d open_issues=%d sources=%s",
            result["coverage"], result["new_events"], result["open_issues"], result["sources"])
    except Exception as e:
        logger.warning("[Scheduler] Agent 管家巡检失败: %s", type(e).__name__)


def _async_rag_rebuild_on_startup() -> None:
    """P5-F:启动时确保 RAG 索引可用(仅当索引为空时才构建)

    修复:不再每次重启 clear + force_reload 全量重嵌入(分钟级浪费,
    ChromaDB 已持久化);索引非空时跳过,保留首次初始化能力。
    """
    try:
        from rag.rag_engine import get_rag_engine
        from paths import KNOWLEDGE_BASE_DIR

        engine = get_rag_engine()
        if engine is None:
            logger.info("[Scheduler] RAG 引擎未启用,跳过启动构建")
            return
        # 防御性:某些 mock/test 场景下 _initialized 属性可能不存在
        if not getattr(engine, "_initialized", False):
            if hasattr(engine, "initialize"):
                try:
                    engine.initialize(knowledge_base_path=str(KNOWLEDGE_BASE_DIR))
                except Exception as e:
                    logger.warning("[Scheduler] RAG 引擎 initialize 失败: %s", e)
                    return
        # 仅当索引为空/不存在时才构建(ChromaDB 已持久化,重启无需全量重嵌入)
        try:
            existing = engine._vector_store.count() if engine._vector_store else 0
        except Exception as e:
            logger.warning("[Scheduler] 查询索引数量失败: %s", e)
            existing = 0
        if existing > 0:
            logger.info("[Scheduler] 索引已有 %d 条记录,跳过启动构建", existing)
            return
        if hasattr(engine, "rebuild_index"):
            count = engine.rebuild_index(str(KNOWLEDGE_BASE_DIR))
            logger.info("[Scheduler] 启动时索引构建完成, 共 %d 个文档块", count)
        else:
            logger.info("[Scheduler] RAG 引擎无 rebuild_index 方法,跳过")
    except Exception as e:
        logger.exception("[Scheduler] 启动时 RAG 构建异常: %s", e)


def start_scheduler() -> BackgroundScheduler:
    """启动调度器(单例)"""
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    with _lock:
        if _scheduler is not None:
            return _scheduler
        sched = BackgroundScheduler(daemon=True, timezone="Asia/Shanghai")

        # 每日 02:00 — 知识/政策增量更新
        sched.add_job(
            _daily_kb_update,
            CronTrigger.from_crontab("0 2 * * *", timezone="Asia/Shanghai"),
            id="daily_kb_update",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # P9.OCR: 每日 02:30 — 轻量级 OCR 增量触发(PDF/图片源)
        sched.add_job(
            _ocr_incremental_job,
            CronTrigger.from_crontab("30 2 * * *"),
            id="ocr_incremental",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # 每日 03:00 — 长期记忆衰减
        sched.add_job(
            _memory_decay,
            CronTrigger.from_crontab("0 3 * * *"),
            id="memory_decay",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # P5-F: 每小时 短→长 整合
        sched.add_job(
            _consolidate_short_to_long,
            CronTrigger.from_crontab("17 * * * *"),  # 17 分每小时(避开 :00 / :30 高峰)
            id="consolidate_short_to_long",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # 每 6 小时 — 短期记忆清理
        sched.add_job(
            _short_term_cleanup,
            CronTrigger.from_crontab("0 */6 * * *"),
            id="short_term_cleanup",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # P4-H: 每 4 小时 — 工作记忆 heartbeat(OpenClaw 风格:清理过期 + 晋升)
        sched.add_job(
            _working_memory_heartbeat,
            CronTrigger.from_crontab("0 */4 * * *"),
            id="working_memory_heartbeat",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        # Dispatches legacy export or the incremental account Wiki according to config.
        from user_profile.obsidian_export import sync_configured_wiki
        from datetime import datetime
        sched.add_job(
            sync_configured_wiki, "interval", seconds=600,
            id="profile_observation_wiki", replace_existing=True,
            max_instances=1, coalesce=True, next_run_time=datetime.now(),
        )
        from knowledge.obsidian_sync import sync_configured_knowledge_vault
        sched.add_job(
            sync_configured_knowledge_vault, "interval", minutes=5,
            id="knowledge_obsidian_sync", replace_existing=True,
            max_instances=1, coalesce=True, next_run_time=datetime.now(),
        )
        from knowledge.neo4j_projection import sync_configured_neo4j
        sched.add_job(sync_configured_neo4j, "interval", minutes=10,
                      id="knowledge_neo4j_projection", replace_existing=True,
                      max_instances=1, coalesce=True, next_run_time=datetime.now())
        sched.add_job(
            _profile_wiki_maintenance,
            CronTrigger.from_crontab('30 4 * * *', timezone='Asia/Shanghai'),
            id='profile_wiki_maintenance', replace_existing=True,
            max_instances=1, coalesce=True,
        )
        sched.add_job(
            _weekly_kb_refresh,
            CronTrigger.from_crontab("0 4 * * sun", timezone="Asia/Shanghai"),
            id="weekly_kb_refresh", replace_existing=True, max_instances=1, coalesce=True,
        )

        # 每 5 小时 — 失败点挖掘(对话 + 反馈 + 错误日志 → failure_report.json)
        sched.add_job(
            _mine_failures_job,
            CronTrigger.from_crontab("23 */5 * * *", timezone="Asia/Shanghai"),
            id="mine_failures",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        sched.add_job(
            _agent_caretaker_job, "interval", minutes=10,
            id="agent_caretaker", replace_existing=True,
            max_instances=1, coalesce=True, next_run_time=datetime.now(),
        )

        sched.start()
        _scheduler = sched
        logger.info("[Scheduler] 启动完成,已注册 %d 个 cron job", len(sched.get_jobs()))

        # P5-F: 启动时后台异步触发 RAG 重建(不阻塞主进程)
        try:
            rebuild_thread = threading.Thread(
                target=_async_rag_rebuild_on_startup,
                name="startup-rag-rebuild",
                daemon=True,
            )
            rebuild_thread.start()
        except Exception as e:
            logger.warning("[Scheduler] 启动后台 RAG 重建线程失败: %s", e)
    return _scheduler


def get_scheduler() -> Optional[BackgroundScheduler]:
    """获取当前调度器(未启动时返回 None)"""
    return _scheduler


def stop_scheduler(wait: bool = False) -> None:
    """停止调度器"""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=wait)
        _scheduler = None
        logger.info("[Scheduler] 已停止")


def reset_scheduler() -> None:
    """重置(测试用)"""
    stop_scheduler(wait=False)
