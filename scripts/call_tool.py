"""Call nspire-mcp tools in order through a real stdio MCP session (the consent box applies).

Usage: python scripts/call_tool.py '<tool>' '<json args>' ['<tool>' '<json args>' ...]
Images are saved under smoke_out/.
"""
import asyncio
import base64
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "smoke_out"


async def main(pairs: list[tuple[str, dict]]) -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "nspire_mcp"], cwd=str(ROOT))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            for name, args in pairs:
                res = await s.call_tool(name, args)
                print(f"== {name} {'ERROR' if res.is_error else 'ok'}")
                for c in res.content:
                    if getattr(c, "type", "") == "text":
                        print(c.text[:4000])
                    elif getattr(c, "type", "") == "image":
                        OUT.mkdir(exist_ok=True)
                        p = OUT / f"{name}_{int(time.time() * 1000)}.png"
                        p.write_bytes(base64.b64decode(c.data))
                        print(f"<image {p}>")


argv = sys.argv[1:]
asyncio.run(main([(argv[i], json.loads(argv[i + 1])) for i in range(0, len(argv), 2)]))
