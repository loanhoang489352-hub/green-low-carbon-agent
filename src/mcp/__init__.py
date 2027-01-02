"""
MCP (Model Context Protocol) 集成

P6.S.16: 为智能体添加 MCP 双向支持
- MCPClient: 连接外部 MCP server(stdio 传输, JSON-RPC 2.0)
- MCPServer: 把本地 tools 暴露为 MCP server
- MCPToolAdapter: 把远程 MCP tool 包装成本地 BaseTool

P10.B: 加 Streamable HTTP 传输(2025-11-25 规范,替代旧 SSE-only)
- StreamableHTTPClient: HTTP POST + SSE 长连接,支持 Origin / session / OAuth stub
- MCPRegistry 按 transport 字段自动分发

stdio 客户端仅需标准库。HTTP、注册表及宿主工具依赖按需加载，
避免最小环境的 stdio 子进程依赖宿主机的 HTTP 客户端。
"""

from importlib import import_module

from .client import MCPClient, MCPClientConfig, MCPServerInfo, MCPTool

_LAZY = {
    "StreamableHTTPClient": ".streamable_client",
    "StreamableHTTPClientConfig": ".streamable_client",
    "StreamableHTTPServerInfo": ".streamable_client",
    "validate_origin": ".streamable_client",
    "PROTOCOL_VERSION": ".streamable_client",
    "MCPToolAdapter": ".adapter",
    "MCPServer": ".server",
    "MCPRegistry": ".registry",
    "get_mcp_registry": ".registry",
}
__all__ = ["MCPClient", "MCPClientConfig", "MCPServerInfo", "MCPTool", *_LAZY]


def __getattr__(name):
    if name not in _LAZY:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(_LAZY[name], __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
