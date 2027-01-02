# 低碳能力下一阶段规划与研究核查记录

2027-01-02 北京时间。交付[开发总计划](../design/green-agent-roadmap-20270102.md)、[专题研究与样例](../design/green-agent-research-20270102.md)和[工程清单](../design/green-agent-delivery-20270102.md)。用户要求多专题研究并编写详细方案。本轮新增规划文档与索引，产品代码、配置、生产数据和服务保持原状。

## 分工和证据

围绕[上次盘点](capability-inventory-20270102.md)分批派发 8 个只读研究子智能体，均已返回。下列结论经整合后进入相应任务。相关资料链接与适用边界集中保存在专题研究中。

| 专题 | 主要判断 | 任务 |
|---|---|---|
| 节能测量与验证 | 账期日均与气象调整分开，缺少基线不归因 | B01–B04 |
| 碳核算、凭证与 LCA | 复用账本并锁定版本，跨来源去重 | C01–C04、G02 |
| 行为科学 | 单独定义计划机会分母，明确退出和随访 | E01、E02、H02 |
| 门到门交通 | 合并直达样本和接驳，验证停检与末班边界 | D01、D02 |
| 设备数据 | 文件先行、家庭侧只读、撤权后拒收 | F01–F03 |
| 平台契约 | 明确空权限、动态发现与真实注册名的关系 | A01、A03、H01 |
| 消费决策 | 相同服务期的维修与换新、余电机会成本 | G01 |
| 隐私交互复核 | 统一委托语义，验证迟到结果、撤回与确认范围 | A04、B03、H03 |

主智能体复核产品基线、注册名、政策时效及排放因子原表，合并时间线、资源假设、迁移规则、实验边界与回退条件。检索公开专业资料未调用高德、12306、气象、设备或私人账号业务接口。未申请或消费额外地图额度。

## 实际检查

核对 `.public-run/release.json`，基线仍为 `20270101-174457-f83768`。工作树原有改动不计入受管版。期间另一工作流在[连续实施记录](continuity-skills-20270101.md)登记了 13 个原子包与编辑界面已在本地通过验证、尚未部署。A03 复用这批结果，仍需对将来候选版本重新验收。[既有沙箱审查](sandbox-audit-20270102.md)用于限定可信宿主实现范围。

以 PowerShell 读取受管指针、`rg -n` 核对 `skill_router.py`、`tool_dispatcher.py`、`persistence.py`、`mcp_green_domain_server.py`、`confirmation.py` 和 `delegation.py`。主智能体通过 `python -B` 导入受管版路由，在工作区根目录用启动注册名构造工具集。下列可复现片段只使用本机对应实例的注册名称，不输出原始日志。日后应将样本冻结为无日志依赖的测试夹具。

```powershell
$r = (Get-Content .public-run/release.json -Raw | ConvertFrom-Json).release
$env:PYTHONPATH = "$r/src"
$env:PYTHONUTF8 = '1'
@'
from pathlib import Path
import re
from agent.skill_router import ProgressiveSkillRouter
s = Path(".public-run/app-b0fa931bf5484e37902e5e3b18adb36e.log").read_text(encoding="utf8", errors="ignore")
tools = [a or b for a,b in sorted(set(re.findall(r"注册工具: ([\w-]+)|MCP tool[: ]+([\w-]+)",s)))]
assert len(tools) == 34
for q in ["查询碳足迹","今天怎么打卡","查看家庭节能打卡","计算饮食碳足迹","查高铁票北京南站到南京南站1月4日"]:
    print(q, ProgressiveSkillRouter().route(q, available_tools=tools).selected_tools)
'@ | python -B -
```

| 合成请求 | 观察结果 |
|---|---|
| 查询碳足迹 | 初始候选没有 carbon_footprint_query，保留了行为量化等其他工具 |
| 今天怎么打卡、查看家庭节能打卡 | 两条请求初始候选均未出现 action_tracker |
| 计算饮食碳足迹 | 含 diet_consumption_lca |
| 查高铁票北京南站到南京南站1月4日 | 仅命中 mcp_rail_server_rail_tickets，未调用外部查询 |

契约专题另在受管副本做合成路由检查。显式空平台上限的样例中，严格许可结果变成未设置，候选范围反而扩大。默认入口未必会传入该上限。两个委托模块对数字 3 的定义亦不同。上述为组件层风险，尚未证明线上发生越权、数据写入或完整对话失败。后续应在冻结副本用模拟执行器补齐调用、确认和持久化四层断言。

## 计划自检和限制

通过临时 Python 断言解析工程清单，检查任务号唯一、依赖均在先、分阶段工时、JSON 对照样例、已引用测试文件、文档相对路径、Markdown 代码围栏和尾部空白。24 项任务分配为 12、13、13、13、13、12 人日，共 76 人日。复算账期、因子、凭证差额、区间、检票余量、打卡分母、维修换新、光伏和补贴合成例。第一轮检查时本实施记录尚未创建，两个反向链接待补。归档后复查四份文档，断言通过，24 个外部参考链接，未发现缺失的本地链接。索引检查 `git diff --check -- docs/PROJECT_MEMORY.md` 退出码为 0。

本轮未跑产品全量测试，未开展真实用户试验、服务实连、数据迁移或上线。公开资料不能证明本项目效果。人日是排期假设，缺凭据、数据、外部权限或独立评审时按设计降级。下一步若进入开发，先重读当时的指针和工作树差异，执行 A01、A02 反例及 A04 的权限契约。规划回退仅需移除本次新增文档与索引条目，保留并行工作。
