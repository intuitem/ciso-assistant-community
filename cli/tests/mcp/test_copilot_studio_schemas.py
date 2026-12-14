import asyncio

from mcp.server.mcpserver import MCPServer

import ca_mcp.server as server

UNSUPPORTED = ("$ref", "$defs", "anyOf", "oneOf", "allOf", "enum")


def _problems(node, path=""):
    if isinstance(node, dict):
        for key in UNSUPPORTED:
            if key in node:
                yield f"{path}/{key}"
        if isinstance(node.get("type"), list):
            yield f"{path}/type"
        if node.get("type") == "array" and "type" not in node.get("items", {}):
            yield f"{path}/items"
        for key, value in node.items():
            yield from _problems(value, f"{path}/{key}")
    elif isinstance(node, list):
        for item in node:
            yield from _problems(item, path)


def test_tool_schemas_stay_within_copilot_studio_limits():
    app = MCPServer("test")
    server._register_on(app, read_only=False, remote=True)
    tools = asyncio.run(app.list_tools())
    problems = [
        f"{tool.name}{problem}"
        for tool in tools
        for problem in _problems(tool.input_schema)
    ]
    assert tools and problems == []
