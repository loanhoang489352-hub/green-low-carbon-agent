# 附录A 核心代码摘录

本附录选取与论文方法直接相关的连续源码片段，便于对照第3—5章理解实现。摘录来自本轮编制时的工作区快照，不等同于第5章187项检查当时的全部源码版本，也不自动代表线上发布版本。各片段保持原始缩进和语句；省略的前后逻辑通过来源行号定位。完整文件与摘录SHA256另存随稿来源记录。

## A.1 证据字段的完整选择

资料压缩以事实及其来源、状态为整体候选，未知、跳过和估计字段具有显式优先序。片段是候选构建部分，后续预算投影见正文4.2节。

来源：`src/agent/context_pack.py`，第137—154行。

代码A-1 证据字段的完整选择

```python
def _fit_profile_facts(value, quota, envelope, render):
    """Keep each value/evidence record whole, or omit that whole field.

    A compact profile must not retain a bare value while dropping its same-level
    fact_evidence. Unknown/skipped and estimates are selected before exact facts;
    selected records retain every original property without numeric rewriting.
    """
    candidates = []
    for domain, fields in value.get("fact_evidence", {}).items():
        if not isinstance(fields, dict):
            continue
        for field, fact in fields.items():
            if isinstance(fact, dict) and {"value", "status", "source"}.issubset(fact):
                candidates.append((domain, field, fact))
    priority = {"unknown": 0, "skipped": 0, "estimated": 1, "confirmed": 2}
    candidates.sort(key=lambda item: priority.get(item[2].get("status"), 3))
    projected = {"fact_evidence": {}, "intake_answers": {},
                 "fields_total": len(candidates), "omitted_fields": len(candidates)}
```

## A.2 账户与任务范围门控

不同来源在进入上下文前进行显式范围检查；未带身份的字符串仍需由调用方使用受账户隔离的读取接口。这一函数片段不能替代HTTP鉴权。

来源：`src/agent/context_pack.py`，第117—124行。

代码A-2 账户与任务范围门控

```python
def _scope_matches(value, user_id, conversation_id, *, conversation=False):
    if not isinstance(value, Mapping):
        return True
    owner = value.get("user_id")
    if owner is not None and str(owner) != user_id:
        return False
    scope = value.get("conversation_id")
    return not (conversation and scope is not None and str(scope) != conversation_id)
```

## A.3 有界执行与软超时

槽位通过非阻塞方式申请，实际Future结束才释放。超时停止等待并报告操作可能仍在进行，不强制终止Python线程，也不自动重试。

来源：`src/agent/tool_runtime.py`，第32—53行。

代码A-3 有界执行与软超时

```python
    def execute(self, call: Callable[[], Any], timeout_seconds: float = 30.0):
        timeout_seconds = float(timeout_seconds)
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise RuntimeLimit("RUN_DEADLINE", "本轮时间预算已用完，工具未启动。")
        if not self._slots.acquire(blocking=False):
            raise RuntimeLimit("TOOL_CAPACITY", "工具执行繁忙，请稍后重试；本次工具未启动。")
        try:
            context = contextvars.copy_context()
            future = self._pool.submit(context.run, call)
        except BaseException:
            self._slots.release()
            raise
        future.add_done_callback(lambda _future: self._slots.release())
        try:
            return future.result(timeout=timeout_seconds)
        except FutureTimeout as exc:
            # Never release this slot here, cancel/retry the call, or wait for
            # executor shutdown: the operation may still be in flight.
            raise RuntimeLimit(
                "TOOL_TIMEOUT", "工具等待超时，已启动的操作可能仍在运行，请勿立即重复提交。",
                may_still_run=True,
            ) from exc
```

## A.4 单轮模型与工具预算

剩余时间、模型调用和工具次数分别检查。预算限制新调用准入，不能取消已经启动的SDK请求。

来源：`src/agent/tool_runtime.py`，第88—105行。

代码A-4 单轮模型与工具预算

```python
    def remaining_seconds(self) -> float:
        return max(0.0, self.timeout_seconds - (self.clock() - self._started_at))

    def check_time(self):
        if self.remaining_seconds <= 0:
            raise RuntimeLimit("RUN_DEADLINE", "本轮时间预算已用完，未继续启动模型或工具。")

    def before_model(self):
        self.check_time()
        if self.model_calls >= self.max_model_calls:
            raise RuntimeLimit("MODEL_CALL_BUDGET", "本轮模型调用预算已用完。")
        self.model_calls += 1

    def before_tool(self):
        self.check_time()
        if self.tool_calls >= self.max_tool_calls:
            raise RuntimeLimit("TOOL_CALL_BUDGET", "本轮工具调用次数已达上限，该工具未启动。")
        self.tool_calls += 1
```

## A.5 有界兴趣分数的原子累加

复合主键按账户和兴趣隔离，UPSERT在数据库内累计并截断到零至一，同时增加观察次数。它保存证据分数，不维护Beta分布参数。

来源：`src/user_profile/learning_store.py`，第25—34行。

代码A-5 有界兴趣分数的原子累加

```python
    def adjust(self, user_id, interest_id, delta):
        conn = self._connection()
        now = datetime.now(timezone.utc).isoformat()
        with conn:
            conn.execute("""INSERT INTO profile_interest_learning VALUES(?,?,?,1,?)
                ON CONFLICT(user_id,interest_id) DO UPDATE SET
                score=MAX(0,MIN(1,profile_interest_learning.score+?)),
                observations=profile_interest_learning.observations+1, updated_at=excluded.updated_at""",
                (user_id, interest_id, max(0, min(1, delta)), now, delta))
        return dict(conn.execute("SELECT interest_id,score FROM profile_interest_learning WHERE user_id=?", (user_id,)))
```

## A.6 家庭规划缺项与城市守卫

设备缺失、家庭人数缺失或非空城市未匹配政策表时返回受阻方案。城市为空不会触发本段的城市条件。该片段之前还有输入类型及有限数值检查，不能将此段视为全部守卫。

来源：`src/agent/energy/planner.py`，第511—529行。

代码A-6 家庭规划缺项与城市守卫

```python
        apps = getattr(profile, "appliances", None)
        if not apps or all(
            (a is None) or (not isinstance(a, str)) or (a.strip() == "")
            for a in apps
        ):
            return self._make_blocked_plan(
                profile,
                f"{GUARD_NO_APPLIANCES}: appliances 列表为空,无法推荐具体行动",
            )
        if profile.family_size is None:
            return self._make_blocked_plan(profile, "GUARD_MISSING_INFO: 请补充家庭人数")

        # 2) GUARD_UNKNOWN_CITY: 城市不在政策表
        city = getattr(profile, "city", "") or ""
        if city and lookup_city_pricing(city) is None:
            return self._make_blocked_plan(
                profile,
                f"{GUARD_UNKNOWN_CITY}: 城市 '{city}' 不在政策表,无法估算节省金额",
            )
```