"""Smoke test: start gts_nx_mcp.py the way an MCP client does (stdio) and call one tool of each group.
Touches no GTS NX window and writes only into a new temporary folder.

    python test_connection.py
"""
import asyncio
import json
import os
import sys
import tempfile

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gts_nx_mcp.py")


async def call(s, name, args=None):
    res = await s.call_tool(name, args or {}, read_timeout_seconds=300)
    text = "\n".join(c.text for c in res.content if getattr(c, "type", "") == "text")
    bad = getattr(res, "isError", False) or getattr(res, "is_error", False)
    print(f"{'ERROR ' if bad else 'ok    '}{name}: {text[:150].replace(chr(10), ' ')}")
    try:
        return json.loads(text)
    except ValueError:
        return {}


async def main():
    tmp = tempfile.mkdtemp(prefix="gtsnx_mcp_test_")
    async with stdio_client(StdioServerParameters(command=sys.executable, args=[SERVER])) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = (await s.list_tools()).tools
            print(f"connected; {len(tools)} tools")
            await call(s, "guide", {"topic": "overview"})
            await call(s, "guide_search", {"query": "GFORC", "max_hits": 2})
            await call(s, "bridge_status")
            await call(s, "gui_windows")
            made = await call(s, "create_3d_gts_model", {"output_gts_path": os.path.join(tmp, "block.gts")})
            if made.get("output_mec_path"):
                await call(s, "run_mec_solver", {"mec_path": made["output_mec_path"], "wait": True})
                await call(s, "inspect_nfxp_file", {"nfxp_path": os.path.join(tmp, "block.nfxp")})
    print("test files are in", tmp)


asyncio.run(main())
