# 附录A 核心代码摘录

以下连续源码片段冻结于2026年10月30日，用于解释第4章的证据组织、范围门控及有界兴趣累积。片段不是完整算法，也不追认为10月29日187项实验的全部受测版本。完整文件与摘录SHA256见随稿来源台账。

## A.1 证据候选的整体组织

此片段构建完整字段候选，按状态安排选择优先级。后续按预算装配或省略，正文的整体选择约束须结合完整函数理解。

来源：`src/agent/context_pack.py`，第137—154行。

代码A-1 证据候选的整体组织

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

## A.2 账户与会话范围门控

带账户标识的材料必须匹配当前用户；启用会话检查时，同时匹配当前会话。未标识的字符串仍需由调用方使用隔离读取接口。

来源：`src/agent/context_pack.py`，第117—124行。

代码A-2 账户与会话范围门控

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

## A.3 兴趣分数的原子更新

分数在数据库内累加并截断至零到一，同时增加观察次数。这是当前有界累积实现，不维护Beta后验充分统计量。

来源：`src/user_profile/learning_store.py`，第25—34行。

代码A-3 兴趣分数的原子更新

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
