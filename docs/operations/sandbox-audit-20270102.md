# Green Agent 沙箱环境成熟度只读核查与分阶段建设方案

- **核查日期**：2027-01-02
- **核查性质**：纯只读代码审查 + 非破坏性隔离实测 + 宿主机只读探测（未修改生产进程，未安装任何外部软件）
- **核查范围**：`src/agent/sandbox_runtime.py`、`src/utils/sandbox.py`、`src/skill_market/safety.py`、`src/agent/tool_runtime.py`、`src/agent/tool_dispatcher.py`、`src/mcp/client.py`、测试隔离脚本 `check.py`，以及本机 Windows 宿主虚拟化/容器底座。

---

## 一、一句话定性结论

**当前沙箱处于「应用层软防护 + 轻量 OS 子进程作业对象（L1.5）」阶段，尚未达到多租户/不可信代码强隔离（L2/L3）标准：**
- **已建好且实测生效**：
  1. `sandbox_python_calc` 的 AST 静态白名单 + 独立 `python -I` 子进程 + Win32 Job Object（内存上限 + `KILL_ON_JOB_CLOSE` 整树强杀）与超时截断（`job_enforced=True` 实测通过）；
  2. `sandbox_env()` 环境变量净化（实测子进程 `os.environ` 中 `KEY`/`SECRET` 类凭据为 `[]`）；
  3. HTML 报告离线沙箱门禁（`audit_html_artifact` 强制 CSP、禁外链脚本/样式/fetch/cookie）；
  4. 技能市场静态 AST 安全扫描（`safety.py`）与 `.zip` 上传防 Zip Slip / 禁可执行脚本 / 运行期默认 `scripts_enabled=False`；
  5. `BoundedToolRuntime` 并发槽位与 `RunBudget` 时间/调用次数软预算。
- **仅应用层软防护（可被底层突破）**：
  1. `sandbox_python_calc` 的禁文件读/禁联网依赖 AST 与 `HTTP_PROXY=http://127.0.0.1:9` 代理黑洞，**缺少 OS 级文件系统隔离与网络命名空间**；
  2. 已安装且显式获批的可执行 Skill 仍在主进程内 `import` 执行（与宿主同一信任域）；
  3. `BoundedToolRuntime` 基于 `ThreadPoolExecutor` 同进程线程执行，超时仅停止等待、无法强杀卡死线程。
- **完全缺失**：
  1. **OS 级文件系统隔离**（无 chroot / AppContainer / mount namespace，实测子进程可直接访问宿主路径与 `.env`）；
  2. **OS 级网络 Egress / SSRF 拦截**（实测 `run_sandboxed(allow_network=False)` 中 raw `socket.connect_ex(('127.0.0.1', 8001))` 返回 `0` 直接连通本机端口）；
  3. **容器/微虚拟机强隔离执行层**（Docker 29.5.2 与 WSL2 Ubuntu 虽已安装但未启用为运行时沙箱底座）；
  4. **按用户独立沙箱容器与磁盘配额隔离**（当前跨用户共享同一宿主机临时目录与主进程内存空间）。

---

## 二、代码侧逐层盘点与实测边界矩阵

### 2.1 实测证据（2027-01-02 本机 Windows 11 + Python 3.14.3 只读运行）

| 实测用例 | 目标模块 | 实际观测输出 | 结论 |
|---|---|---|---|
| 合法数学计算 | `run_isolated_python_calc` | `CALC_OK: True, job_enforced: True` | Win32 Job Object 内存上限与进程树强杀真实生效 |
| `open("D:/green-agent/AGENTS.md")` | `run_isolated_python_calc` | `CALC_OPEN_FILE: False, sandbox_static_reject:open(` | AST/Token 静态门禁成功拦截 |
| 子进程读取环境变量与宿主机 `.env` | `run_sandboxed(READ_ONLY)` | `ENV_SECRETS: [] \| CAN_READ_HOST: True \| CAN_READ_DOTENV: True` | 环境变量已净化，但**无 OS 文件系统隔离，可直接读 `.env`** |
| 子进程原始 TCP 探测本机 `127.0.0.1:8001` | `run_sandboxed(allow_network=False)` | `RAW_SOCKET_LOOPBACK_CODE: 0` | `HTTP_PROXY` 黑洞无法阻断 raw socket，**无 OS Egress/SSRF 隔离** |

### 2.2 六大链路五维隔离能力核查

| 执行链路 | 进程隔离 | 文件系统隔离 | 网络 Egress 隔离 | 资源限额 | 跨用户执行隔离 |
|---|---|---|---|---|---|
| `sandbox_python_calc` (`src/agent/sandbox_runtime.py`) | 独立 `python -I` 子进程 + Win32 Job Object / POSIX rlimit | 仅 AST 禁止 `open/pathlib` + 独立 `TemporaryDirectory`；**无 OS 挂载隔离** | 仅 AST 禁 `socket/urllib` + `HTTP_PROXY` 黑洞；**无 OS 禁网** | 内存 256MiB、超时 5s、输出 256KiB | 每次调用独立临时目录，无宿主秘钥；但共享宿主 FS 视角 |
| `utils/sandbox.py` (`run_sandboxed`) | 子进程 + Win32 Job Object (`ProcessMemoryLimit` + `KILL_ON_JOB_CLOSE`) / POSIX `RLIMIT_AS/CPU/NOFILE` | **无**（与父进程共享宿主 FS 读写权限） | **无**（仅 `HTTP_PROXY=127.0.0.1:9`，raw socket 可直连私网/外网） | 内存/超时/输出字节上限；Windows 无 CPU 时间配额与磁盘配额 | 共享宿主用户权限与 `%TEMP%` |
| `src/skill_market/safety.py` + 扩展加载器 | **无**（安装后在主进程内 `import` 执行，同一信任域） | 静态扫描 `fs:write/fs:delete` 权限声明；无运行期 FS 沙箱 | 静态扫描 `network:outbound`；无运行期 Egress 白名单 | 无独立资源限额 | 扩展按全局安装态加载；个人 `.zip`/自建技能强制 `scripts_enabled=False` 避免执行代码 |
| `src/agent/tool_runtime.py` (`BoundedToolRuntime`) | **无**（`ThreadPoolExecutor` 同进程线程池） | 无 | 无 | 并发槽位（默认 8）、调用预算（`max_tool_calls=8`）、墙钟超时（超时不强杀线程） | 依赖上层 `user_id` 显式透传与路由校验，共享进程地址空间 |
| `src/agent/tool_dispatcher.py` | 同上（复用 `BoundedToolRuntime`） | 仅 Schema 参数校验与内部敏感键剥离（`_INTERNAL_ARGUMENTS`） | 仅业务级防未授权调用，无网络层拦截 | 继承 `RunBudget` | 显式校验 `user_id` 非空，防跨用户记忆读写 |
| `src/mcp/client.py` (MCP stdio) | 独立 `subprocess.Popen`（复用 `sandbox_env` + `sandbox_popen_kwargs`） | **无**（MCP 子进程可读写宿主路径） | **无**（MCP 服务按需联网，无域名白名单或私网 SSRF 防护） | Windows 侧 `sandbox_popen_kwargs` 仅设 `CREATE_NO_WINDOW`，**未绑定 Win32 Job Object**；单次请求 30s 超时 | 长驻 MCP 子进程跨所有用户共享 |
| 测试隔离脚本 (`check.py`) | 独立 `pytest` 子进程 | 复制源码/配置到临时目录运行，隔离 `data-prod/` | 无额外断网限制（测试自身 mock 外部依赖） | 依赖测试超时 | 仅用于离线回归，非生产运行时沙箱 |

---

## 三、本机 Windows 宿主机基础设施只读探测

| 组件 | 探测结果 | 说明 |
|---|---|---|
| Python | `Python 3.14.3` | 宿主运行时正常 |
| Docker CLI | `Docker version 29.5.2, build 79eb04c` | **已安装**；当前 Docker Desktop 后台引擎未启动（`npipe:////./pipe/dockerDesktopLinuxEngine` 未连接） |
| Podman | `NOT_INSTALLED` | 未安装 |
| WSL2 | **已安装（WSL 2）** | 已存在两个发行版：`Ubuntu`（Stopped, v2）与 `docker-desktop`（Stopped, v2） |

**结论**：本机已具备 WSL2 + Docker 29.5.2 完整底座（无需采购新硬件或重装系统），只要后续经群主批准启动 Docker Desktop / WSL2，即可无缝落地 P1 容器沙箱。

---

## 四、分阶段可落地沙箱建设蓝图（Windows 宿主 + 未来 Linux 云端）

### 阶段 P0：进程 + 文件系统 + 超时 + Egress 零信任底座（1–2 周，零外部依赖）
- **目标**：在不强依赖 Docker 启动的前提下，先堵住当前最危险的 3 个缺口（MCP 未绑 Job Object、SSRF 私网直连、`.env` 同目录暴露）。
- **技术选型**：
  - 进程/资源：将 `src/mcp/client.py` 长驻子进程统一纳入 `_Win32JobObject`（补充 `PerJobUserTimeLimit` CPU 限额与 `ActiveProcessLimit` 防 fork 炸弹）；Linux 侧补充 `RLIMIT_NPROC` 与 `RLIMIT_FSIZE`。
  - 网络 Egress：新增统一 `src/utils/egress_guard.py`（DNS 解析后拦截 `127.0.0.0/8`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`169.254.169.254` 及 IPv6 loopback/ULA），强制接入所有 HTTP 工具、OCR、Playwright 与 MCP 请求。
  - 文件系统与凭据：Windows 宿主机将 `.env` 与 `data-prod/` 迁移至独立低权限 ACL 目录，非必要子进程在 Windows 上使用 Restricted Token / AppContainer（或专用低权服务账号）运行，阻断对 `.env` 与 `data-prod/` 的读取。
- **改造文件**：`src/utils/sandbox.py`、`src/utils/egress_guard.py`（新增）、`src/mcp/client.py`、`src/agent/sandbox_runtime.py`。
- **验收标准**：
  1. 隔离单测实测 `egress_guard` 100% 拦截 `127.0.0.1`、内网 IP 与元数据 IP；
  2. MCP 子进程异常退出或主进程关闭时 0 僵尸残留；
  3. 沙箱子进程无法读取 `.env` 与 `data-prod/`。

### 阶段 P1：Docker / WSL2 无特权只读容器执行高风险负载（2–3 周，利用本机已有 Docker 29.5.2）
- **目标**：将 **Skill 可执行脚本、Python 复杂计算/图表、Playwright 渲染、PDF/账单 OCR** 全部移出主进程，进入一次性无特权容器执行。
- **技术选型**：
  - 运行时：抽象 `SandboxExecutor` 接口（`LocalJobExecutor` / `DockerContainerExecutor`），通过 `GREEN_AGENT_SANDBOX_BACKEND=docker` 灰度切换。
  - 容器强安全参数：`--network=none`（纯计算/OCR）或经受控 Egress 代理容器、`--read-only` 根文件系统、`--cap-drop=ALL`、`--security-opt=no-new-privileges`、`--user 65534:65534`、`--cpus=1 --memory=256m --pids-limit=64`、`--tmpfs /tmp:rw,noexec,nosuid,size=64m`。
  - 跨用户隔离：每次任务挂载独立用户临时卷 `/workspace:ro` 与 `/out:rw`（限额 20MB），任务结束立即销毁容器（`--rm`）。
- **改造文件**：`src/utils/sandbox_docker.py`（新增）、`src/agent/sandbox_runtime.py`、`src/skill_market/loader.py`（支持容器化子进程 RPC 跑扩展脚本）。
- **成本与前置**：本机启动 Docker Desktop（或 WSL2 内 systemd + dockerd），单次热池容器冷启动 `< 300ms`，零额外云费用。
- **验收标准**：
  1. 容器内 `open('/host/.env')`、`socket.connect(('127.0.0.1', 8001))`、`os.fork()` 炸弹全部被 OS 内核硬拦截；
  2. 10 并发跨用户任务零文件串读、零容器泄漏。

### 阶段 P2：Linux 云端 MicroVM / gVisor 多租户强隔离与全链路审计（上线规模化阶段）
- **目标**：面向公网多租户开放第三方社区 Skill 脚本执行与在线代码评测，实现内核级强隔离。
- **技术选型**：
  - 云端 Linux 宿主机采用 **gVisor (`runsc`)**（与现有 Docker/K8s 无缝兼容，拦截全部系统调用）或 **Firecracker MicroVM**（独立轻量内核，适合高敏多租户）。
  - 网络层：Cilium / eBPF 或独立 Egress Proxy 按 Skill 清单白名单域名放行并记录全部出站审计日志。
  - 审计与配额：按 `(tenant_id, user_id)` 统计 CPU 秒数、内存峰值、磁盘 I/O 与拒绝事件，超限自动熔断并写入不可篡改审计日志。
- **验收标准**：
  1. 通过标准容器逃逸与内核 syscall 模糊测试；
  2. 每个租户独立沙箱配额与完整执行审计回执可追溯。
