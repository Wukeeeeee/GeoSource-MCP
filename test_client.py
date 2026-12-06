#!/usr/bin/env python3
"""GeoSource MCP 客户端冒烟测试：以 stdio 子进程启动 server.py，
调用 search_gis_services(keyword="DEM", limit=30) 并打印真实返回。"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def main(installed):
    args = ["-I", "-m", "server"] if installed else [str(Path(__file__).with_name("server.py"))]
    params = StdioServerParameters(command=sys.executable, args=args)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(
                "search_gis_services", {"keyword": "DEM", "limit": 30}
            )
            if result.isError:
                raise RuntimeError(result.content)
            data = json.loads(next(block.text for block in result.content if block.type == "text"))
            if not data.get("results"):
                raise RuntimeError(f"Expected DEM entries from the shipped catalog: {data}")
            print(f"GeoSource stdio: received {data['total_returned']} DEM catalog entries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed", action="store_true", help="Test the installed package, not the source tree")
    asyncio.run(main(parser.parse_args().installed))
