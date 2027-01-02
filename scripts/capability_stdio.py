"""Small synchronous JSON-RPC host for fixed, explicitly named capabilities."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))


def tool(name, description, properties, required):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": properties, "required": list(required),
        "additionalProperties": False,
    }}


def serve(server, specs, dispatch):
    schema = {s["name"]: s["inputSchema"] for s in specs}
    for line in sys.stdin:
        rid = None
        try:
            request = json.loads(line)
            rid = request.get("id")
            if rid is None:
                continue
            method = request.get("method")
            if method == "initialize":
                result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                          "serverInfo": {"name": server, "version": "1.0.0"}}
            elif method == "tools/list":
                result = {"tools": specs}
            elif method == "ping":
                result = {}
            elif method == "tools/call":
                params = request["params"]
                name = params["name"]
                args = params.get("arguments", {})
                spec = schema[name]
                if (not isinstance(args, dict) or set(args) - spec["properties"].keys()
                        or set(spec["required"]) - args.keys()):
                    raise ValueError()
                data = dispatch(name, args)
                result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, allow_nan=False)}]}
            else:
                raise KeyError()
            reply = {"result": result}
        except (ValueError, KeyError, TypeError):
            reply = {"error": {"code": -32602, "message": "工具或输入参数无效，请检查请求"}}
        except Exception:
            # Exceptions from transport libraries often contain a URL, key or local path.
            reply = {"error": {"code": -32001, "message": "服务不可用，未取得可靠结果"}}
        print(json.dumps({"jsonrpc": "2.0", "id": rid, **reply}, ensure_ascii=False), flush=True)
