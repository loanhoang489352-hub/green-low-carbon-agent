"""Standalone, network-blocked component probe. Run from the project or set GREEN_AGENT_ROOT."""
import gc
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("GREEN_AGENT_ROOT", HERE.parents[3])).resolve()
FILES = ["memory/short_term.py", "memory/working.py", "memory/structured.py",
         "agent/context_pack.py", "agent/context_compactor.py", "agent/core.py",
         "llm/client.py", "user_profile/domains.py"]
CASES = [
    ("洗衣", "夜间低价时段", "日间静音优先", "只洗婴儿衣物", "对照两种洗涤程序"),
    ("空调", "房间尽快降温", "优先避免直吹", "今晚只开卧室", "安排睡前温控"),
    ("热水", "长时间保温", "按需提前预热", "今晚只有一人洗澡", "核对热水时段"),
    ("照明", "优先暖色灯光", "优先节省灯具费用", "今晚书房有人读书", "拟定客厅开灯计划"),
    ("通勤", "优先减少换乘", "优先减少步行", "今天携带大件物品", "比较两条上班路线"),
    ("采购", "单件价格最低", "优先减少包装", "仅采购一日用量", "筛选两种包装规格"),
]
ARMS = ("full", "long_frozen", "no_short", "no_working", "no_long", "no_memory",
        "new_session", "empty_account")


def run(temp):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "src"))
    os.environ.update(DATA_DIR=str(temp), KNOWLEDGE_BASE_DIR=str(temp / "kb"),
                      ENV_FILE=str(temp / "nonexistent"), LOG_FILE=str(temp / "run.log"),
                      LLM_MOCK="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    blocked = []

    def guard(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            blocked.append("network")
            raise RuntimeError("network disabled")
        if event == "sqlite3.connect" and not Path(args[0]).resolve().is_relative_to(temp):
            blocked.append("database")
            raise RuntimeError("database outside isolated directory")
        if event == "open" and isinstance(args[0], (str, bytes)):
            p = Path(os.fsdecode(args[0])).resolve()
            if p.is_relative_to(ROOT) and (p.name.startswith(".env") or
                    any(p.is_relative_to(ROOT / n) for n in ("data", "data-prod", "data-dev"))):
                blocked.append("private")
                raise RuntimeError("private input disabled")

    sys.addaudithook(guard)
    import paths
    assert paths.DATA_DIR == temp
    from agent.core import GreenAgent
    from db.connection import close_all
    from llm.client import build_chat_prompt
    from memory.structured import StructuredMemory
    from memory.short_term import get_short_term_memory
    from memory.working import get_working_memory
    short, working, long = get_short_term_memory(), get_working_memory(), StructuredMemory()
    rows = []
    for n, (topic, old, new, constraint, goal) in enumerate(CASES):
        query = f"请结合我的偏好继续分析{topic}方案。"
        tags = dict(constraint=constraint, goal=goal, new=new, old=old)
        for arm in ARMS:
            uid, cid = f"test-{n}-{arm}", f"dialogue-{n}-{arm}"
            for utterance in [f"关于{topic}，我偏好{old}。", f"更正一下，改为{new}。这次{constraint}。"]:
                assert short.add_messages(cid, [
                    {"role": "user", "content": utterance},
                    {"role": "assistant", "content": "已收到。"}], user_id=uid)
            assert working.set(uid, "active_goal", goal, conversation_id=cid)
            versions = []
            for day, choice in ([(1, old)] if arm == "long_frozen" else
                                [(1, old), (2, new), (1, old)]):
                versions.append(long.upsert(
                    user_id=uid, kind="semantic", key="preference.priority",
                    value={"field": "priority", "value": f"{topic}：{choice}"},
                    source_ref=f"synthetic-turn-{day}",
                    source_updated_at=f"2026-12-0{day}T12:00:00+08:00", confidence=1.0))
            if arm in ("new_session", "empty_account"):
                cid += "-fresh"
            if arm == "empty_account":
                uid += "-fresh"
            history = [] if arm in ("no_short","no_memory") else short.get_conversation_history(cid)
            work = "" if arm in ("no_working","no_memory") else working.snapshot_for_prompt(uid,conversation_id=cid)
            # This production method is stateless and does not access self.
            memories = [] if arm in ("no_long","no_memory") else GreenAgent._recall_memories(None,query,uid,limit=3)
            prompt = build_chat_prompt(user_message=query, user_id=uid, conversation_id=cid,
                                       conversation_history=history, working_memory=work,
                                       recent_memories=memories)
            assert prompt[-1] == {"role":"user","content":query}
            texts = [m["content"] for m in prompt[:-1]]
            markers = {key:[j for j,text in enumerate(texts) if word in text]
                       for key,word in tags.items()}
            flags = {key:bool(indexes) for key,indexes in markers.items()}
            flags.update({f"long_{key}":any(tags[key] in m["content"] for m in memories)
                          for key in ("new","old")})
            flags["both_in_prompt"] = flags["old"] and flags["new"]
            rows.append(dict(arm=arm, case=n+1, topic=topic, query=query, versions=versions,
                             markers=markers, flags=flags, recalled=[m["content"] for m in memories]))
    close_all()
    gc.collect()
    assert not blocked, blocked
    counts = {a:{k:sum(r["flags"][k] for r in rows if r["arm"] == a)
                 for k in rows[0]["flags"]} for a in ARMS}
    return {"n_per_arm":len(CASES),"counts":counts,"rows":rows,"network":False,
            "python":sys.version.split()[0],
            "hashes":{f:hashlib.sha256((ROOT/"src"/f).read_bytes()).hexdigest() for f in FILES}}


if __name__ == "__main__":
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as directory:
        try:
            os.chdir(directory)
            result = run(Path(directory).resolve())
        finally:
            os.chdir(cwd)
    out = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    (HERE/"results.json").write_text(out,encoding="utf-8")
    for name, counts in result["counts"].items():
        print(name, counts)
