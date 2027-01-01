# plugins/core_tools.py
"""
内置工具插件 —— 把核心工具挂到插件系统,实现"核心零硬编码能力"。

迁移自 src/server/app.py::_register_all_tools_and_skills 的硬编码注册。
新增/替换工具,直接改这个插件即可,核心代码不再涉及工具清单。
"""
from __future__ import annotations

from agent.tools.extended import (
    TravelPlanningTool,
    KnowledgeRetrievalTool,
    LiveSearchTool,
    CarbonFootprintTool,
    CarbonBehaviorQuantificationTool,
    ReportExportTool,
)
from agent.skills.energy_planning_skill import (
    HouseholdProfileTool,
    EnergyPlannerTool,
    EnergyActionTrackerTool,
)
from agent.tools.meta_tools import (
    SandboxPythonCalcTool,
    DiscoverToolsTool,
)
from agent.tools.memory_tools import (
    ReadOffloadTool,
    MemorySearchTool,
    MemoryRememberTool,
)


# (ToolClass, category, tags) —— 与旧硬编码清单一一对应 + 沙箱精算与中途工具发现 + Codex 记忆工具
TOOLS = [
    (TravelPlanningTool, "travel", ["navigation", "carbon", "weather"]),
    (KnowledgeRetrievalTool, "knowledge", ["rag", "search"]),
    (LiveSearchTool, "knowledge", ["search", "realtime", "news", "network"]),
    (CarbonFootprintTool, "carbon", ["calculation", "footprint"]),
    (CarbonBehaviorQuantificationTool, "carbon", ["calculation", "methodology"]),
    (ReportExportTool, "report", ["export", "pdf"]),
    (HouseholdProfileTool, "energy", ["household", "profile", "energy"]),
    (EnergyPlannerTool, "energy", ["plan", "saving", "energy"]),
    (EnergyActionTrackerTool, "energy", ["track", "completion", "energy"]),
    (SandboxPythonCalcTool, "compute", ["sandbox", "python", "calculation", "payback"]),
    (DiscoverToolsTool, "meta", ["discovery", "unlock", "flexibility"]),
    (ReadOffloadTool, "memory", ["offload", "artifact", "pagination"]),
    (MemorySearchTool, "memory", ["recall", "episodic", "archive", "history"]),
    (MemoryRememberTool, "memory", ["remember", "preference", "constraint"]),
]


def register(api) -> None:
    for ToolCls, cat, tags in TOOLS:
        api.register_tool(ToolCls(), category=cat, tags=tags)
