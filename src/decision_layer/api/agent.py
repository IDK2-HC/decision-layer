"""Execution capability granted by the authenticated MCP transport."""

from fastapi import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from ..core.errors import DecisionLayerError
from ..i18n import _


_MCP_INVOCATION = object()


class AgentExecutionRequired(DecisionLayerError):
    code = "AGENT_EXECUTION_REQUIRED"
    http_status = 403


def agent_dispatch(app: ASGIApp) -> ASGIApp:
    """Mark only in-process calls made by the MCP dispatcher."""

    async def dispatch(scope: Scope, receive: Receive, send: Send) -> None:
        await app({**scope, "decision_layer.execution": _MCP_INVOCATION}, receive, send)

    return dispatch


def is_agent_request(request: Request) -> bool:
    return request.scope.get("decision_layer.execution") is _MCP_INVOCATION


async def require_agent_execution(request: Request) -> None:
    if not is_agent_request(request):
        raise AgentExecutionRequired(_("Run or continue the analysis in a connected AI client."))
