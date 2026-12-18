"""Check the installed MCP profile over the stdio entry point."""

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

EXPECTED_TOOLS = {
    "archive_method",
    "archive_recipe",
    "check_authoring",
    "complete_run",
    "find_recipes",
    "finish_skill_step",
    "get_method",
    "get_my_permissions",
    "get_recipe",
    "get_run",
    "get_semantic_catalog",
    "get_skill_query",
    "list_methods",
    "list_my_runs",
    "preview_recipe",
    "query_cube",
    "run_skill_query",
    "run_step",
    "save_method",
    "save_recipe",
    "set_run_scope",
    "start_analysis",
}


def payload(result, *, allow_error=False):
    assert not result.is_error, result
    value = result.structured_content or json.loads(result.content[0].text)
    if not allow_error:
        assert not value.get("error"), value
    return value


@asynccontextmanager
async def installed_session(api_url=None, token_file=None):
    environment = {"DL_MCP_RECIPES": "on"}
    if api_url:
        environment.update(DL_API_URL=api_url, DL_WEB_URL=f"{api_url}/ui")
    if token_file:
        environment["DL_LOCAL_MCP_TOKEN_FILE"] = str(token_file)
    server = StdioServerParameters(
        command=str(Path(sys.executable).parent / "decision-layer-mcp"),
        env=environment,
    )
    async with (
        stdio_client(server) as (read, write),
        ClientSession(read, write) as client,
    ):
        initialized = await client.initialize()
        assert "맨 위에 presentation.run_link" in initialized.instructions
        assert "맨 아래에 접을 수 있는 presentation.verification_details" in initialized.instructions
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert names == EXPECTED_TOOLS, (names - EXPECTED_TOOLS, EXPECTED_TOOLS - names)
        yield client


async def verify_mcp():
    async with installed_session():
        print(f"PASS: installed stdio initialization and all {len(EXPECTED_TOOLS)} standard tools.")


if __name__ == "__main__":
    asyncio.run(verify_mcp())
