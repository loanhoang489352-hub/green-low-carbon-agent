"""冒烟:持久化流式运行 + 技能市场(真 HTTP)"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
BASE = os.environ.get("SMOKE_BASE", "http://127.0.0.1:8099")

try:  # Windows 控制台默认 GBK,中文输出会炸
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def http(path, method="GET", body=None, token=None, accept=None, stream=False):
    url = BASE + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        resp = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw}
    raw = resp.read().decode("utf-8")
    return resp.status, (raw if stream else json.loads(raw))


def sse_events(path, token, timeout=30):
    """读 SSE 到 end 事件为止,返回 (帧列表, 原始文本)。"""
    req = urllib.request.Request(
        BASE + path,
        headers={"Authorization": "Bearer " + token, "Accept": "text/event-stream"},
    )
    frames, buf = [], ""
    deadline = time.time() + timeout
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while time.time() < deadline:
            chunk = resp.read(1)
            if not chunk:
                break
            buf += chunk.decode("utf-8", errors="replace")
            while "\n\n" in buf:
                block, buf = buf.split("\n\n", 1)
                if block.startswith(":"):
                    continue
                ev, data, sid = "message", [], None
                for line in block.split("\n"):
                    if line.startswith("event:"):
                        ev = line[6:].strip()
                    elif line.startswith("data:"):
                        data.append(line[5:].strip())
                    elif line.startswith("id:"):
                        sid = int(line[3:].strip())
                frames.append((sid, ev, "\n".join(data)))
                if ev == "end":
                    return frames, ""
    return frames, buf


def main():
    from auth.account_manager import AccountManager

    mgr = AccountManager()
    name = "smoke_" + os.urandom(4).hex()
    assert mgr.register(name, "smoke-pass-123")["success"]
    login = mgr.login(name, "smoke-pass-123")
    token = login.get("session_id") or login.get("token")
    print("login ok, token:", (token or "")[:12], "...")

    # ① 技能市场目录
    status, payload = http("/api/skills", token=token)
    print(f"[skills] catalog status={status} count={payload.get('count')}")
    scopes = {}
    for item in payload.get("skills", []):
        scopes[item["scope"]] = scopes.get(item["scope"], 0) + 1
    print("[skills] by scope:", scopes)

    # ② 安装第一方低碳出行包
    status, payload = http("/api/skills/install", "POST",
                           {"source": "local:skills/low-carbon-travel"}, token=token)
    print(f"[skills] install status={status} ->",
          (payload.get("skill") or {}).get("name"),
          (payload.get("skill") or {}).get("applied", {}).get("status"))

    # ③ 自检
    status, payload = http("/api/skills/doctor", token=token)
    print(f"[skills] doctor status={status} ok={payload.get('ok')}")
    for pkg in payload.get("packages", []):
        print("   -", pkg["name"], "ok=", pkg["ok"], "warnings=", pkg.get("warnings"))

    # ④ 开始一轮持久化运行
    status, payload = http("/api/runs", "POST", {
        "message": "北京到上海怎么走更低碳?",
        "client_run_id": "smoke-cr-1",
    }, token=token)
    print(f"[runs] start status={status} stream={payload.get('stream_id')} cursor={payload.get('cursor')}")
    stream_id = payload["stream_id"]

    # ⑤ 幂等:同一 client_run_id 重复提交
    status, payload2 = http("/api/runs", "POST", {
        "message": "北京到上海怎么走更低碳?",
        "client_run_id": "smoke-cr-1",
    }, token=token)
    print(f"[runs] idempotent status={status} same_id={payload2.get('stream_id') == stream_id} "
          f"reused={payload2.get('reused')}")

    # ⑥ SSE 读事件
    frames, _ = sse_events(f"/api/runs/{stream_id}/events?after=0", token)
    kinds = [(sid, ev) for sid, ev, _ in frames]
    print(f"[runs] sse frames={len(frames)} kinds={kinds[:6]}...")
    deltas = [d for _, ev, d in frames if ev == "delta"]
    joined = "".join(json.loads(d).get("text", "") for d in deltas)
    print(f"[runs] delta count={len(deltas)} chars={len(joined)}")
    print(f"[runs] first delta sample: {joined[:40]!r}")

    # ⑦ 断线重连:按 after=3 只补后续事件
    frames2, _ = sse_events(f"/api/runs/{stream_id}/events?after=3", token)
    seqs2 = [sid for sid, _, _ in frames2 if sid is not None]
    print(f"[runs] resume after=3 -> {len(frames2)} frames, min seq={min(seqs2) if seqs2 else None} "
          f"(应 > 3)")

    # ⑧ 运行快照 + 监控
    status, snap = http(f"/api/runs/{stream_id}", token=token)
    print(f"[runs] snapshot status={status} run_status={snap.get('status')} phase={snap.get('phase')!r} "
          f"partial_len={len(snap.get('partial_text') or '')}")
    status, stats = http("/api/stream/stats", token=token)
    print("[runs] stats:", {k: v for k, v in stats["metrics"]["stream"].items()
                             if k in ("total_runs", "completed", "events_total", "reconnects",
                                      "replayed_events", "completion_rate")})

    # ⑨ 卸载技能包
    status, payload = http("/api/skills/uninstall", "POST", {"name": "low-carbon-travel"}, token=token)
    print("[skills] uninstall status=", status, payload.get("status"))


if __name__ == "__main__":
    main()
