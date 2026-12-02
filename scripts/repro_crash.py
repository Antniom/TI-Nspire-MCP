"""Minimal repro for the native crash seen after a Calculator syntax error.

Runs only through the MCP server (consent box applies): `1/0+` then `5` then `7*6`.
"""
import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "nspire_mcp"], cwd=str(ROOT))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            for e in ["1/0+", "5", "7*6"]:
                res = await s.call_tool("nspire_calculate", {"expression": e})
                text = [getattr(c, "text", "") for c in res.content][:1]
                print(e, "->", "ERROR" if res.is_error else "ok", text[0][:160] if text else "", flush=True)


asyncio.run(main())
