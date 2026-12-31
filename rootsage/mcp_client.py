"""A tiny MCP client: start our server as a separate program and use it like any AI app would."""
from __future__ import annotations

import sys
from collections.abc import Callable

from mcp import Client, StdioServerParameters


def server_command(case_id: str) -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable, args=["-m", "rootsage", "serve-mcp", case_id])


async def explore(server, tool: str = "", service: str = "", show: Callable[[str], None] = print) -> bool:
    """List the tools, or call one of them. Returns False if the tool reported an error."""
    async with Client(server) as client:
        if not tool:
            for item in (await client.list_tools()).tools:
                needs = ", ".join(item.input_schema.get("properties", {}))
                show(f"{item.name}({needs})\n    {(item.description or '')[:100]}")
            return True
        result = await client.call_tool(tool, {"service": service} if service else {})
        show("\n".join(part.text for part in result.content if part.type == "text"))
        return not result.is_error
