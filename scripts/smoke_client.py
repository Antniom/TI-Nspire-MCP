"""End-to-end smoke test: spawns the server over stdio and calls tools.

Usage: python scripts/smoke_client.py [--gui]
"""
import asyncio
import base64
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "smoke_out"


def show(res):
    parts = []
    for c in res.content:
        if getattr(c, "type", "") == "text":
            parts.append(c.text[:600])
        elif getattr(c, "type", "") == "image":
            OUT.mkdir(exist_ok=True)
            p = OUT / f"img_{len(list(OUT.iterdir()))}.png"
            p.write_bytes(base64.b64decode(c.data))
            parts.append(f"<image saved {p}>")
    return ("ERROR " if res.is_error else "") + "\n".join(parts)


async def main(gui: bool):
    params = StdioServerParameters(command=sys.executable, args=["-m", "nspire_mcp"], cwd=str(ROOT))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            print("TOOLS:", [t.name for t in tools.tools])
            for q in ["drawString", "setExpression", "on.paint", "timer.start"]:
                res = await s.call_tool("lua_api_search", {"query": q, "limit": 3})
                print(f"\n== search {q}\n", show(res))
            res = await s.call_tool("lua_check_syntax", {"code": "x = 1 // 2\nfunction f( end"})
            print("\n== syntax\n", show(res))
            if gui:
                print("\n== status\n", show(await s.call_tool("nspire_status", {})))
                for e, a in [("sqrt(2)*3+1/7", False), ("sqrt(2)*3+1/7", True), ("1/0+", False), ("5", False), ("2^10", False), ("qq*2", False), ("7*6", False)]:
                    res = await s.call_tool("nspire_calculate", {"expression": e, "approximate": a})
                    print(f"\n== calc {e} approx={a}\n", show(res))
                code = (
                    "function on.paint(gc)\n"
                    "  gc:setColorRGB(0,0,200)\n"
                    "  gc:drawString(\"SMOKE \" .. platform.apiLevel, 20, 40)\n"
                    "end\nprint(\"smoke-ok\")\n"
                )
                res = await s.call_tool("nspire_run_lua_script", {"code": code, "title": "smoke", "new_page": True})
                print("\n== run lua\n", show(res))
                res = await s.call_tool("nspire_run_lua_script", {"code": "error('boom')", "title": "smoke"})
                print("\n== run lua runtime error\n", show(res))


asyncio.run(main("--gui" in sys.argv))
