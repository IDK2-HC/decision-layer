"""Relay the packaged stdio client to an authenticated local MCP server."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
import httpx2

from ..env import env
from .local_token import read_local_token


def run_stdio(instructions: str) -> None:
    base = urlsplit(env("DL_API_URL", "http://127.0.0.1:8000"))
    if (base.scheme != "http" or base.hostname not in {"127.0.0.1", "localhost", "::1"}
            or base.username or base.password or base.path not in ("", "/")
            or base.query or base.fragment):
        raise SystemExit("Point DL_API_URL at the local Decision Layer origin.")
    path = env("DL_LOCAL_MCP_TOKEN_FILE")
    if not path:
        raise SystemExit("Start decision-layer demo and use its DL_LOCAL_MCP_TOKEN_FILE setting.")
    try:
        token = read_local_token(path)
    except (OSError, ValueError) as exc:
        raise SystemExit("The local Agent credential could not be read.") from exc
    asyncio.run(_relay(f"http://{base.netloc}/mcp", token, instructions))


async def _relay(endpoint: str, token: str, instructions: str) -> None:
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=120,
                                  trust_env=False) as client:
        @asynccontextmanager
        async def upstream(ctx):
            params = ctx.session.client_params
            async with streamable_http_client(endpoint, http_client=client) as (read, write):
                async with ClientSession(read, write, client_info=params.client_info if params else None) as session:
                    await session.initialize()
                    yield session

        async def list_tools(ctx, params):
            async with upstream(ctx) as session:
                return await session.list_tools(params=params)

        async def call_tool(ctx, params):
            async with upstream(ctx) as session:
                return await session.call_tool(params.name, params.arguments)

        server = Server("decision-layer", instructions=instructions,
                        on_list_tools=list_tools, on_call_tool=call_tool)
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
