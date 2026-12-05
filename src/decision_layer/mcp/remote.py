"""Authenticated streamable HTTP MCP backed by an in-process API transport."""
from __future__ import annotations

from hmac import compare_digest
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ..api.agent import agent_dispatch
from ..core.errors import DecisionLayerError
from ..i18n import _, negotiate, reset_locale, set_locale
from ..login.tokens import PREFIX
from ..settings import Settings
from .local_token import read_local_token

PATH = "/mcp"


def _authority(host: str) -> str:
    return f"[{host}]" if ":" in host else host


class _RequireAccessToken:
    def __init__(self, app: ASGIApp, settings: Settings, api: ASGIApp, login=None) -> None:
        self.app, self.settings, self.login = app, settings, login
        host = next(iter(settings.http_allowed_hosts), "localhost")
        base_url = login.config.public_url if login else f"http://{_authority(host)}"
        self.dispatch = (agent_dispatch(api), base_url)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        from .server import REQUEST_API, REQUEST_LOCALE, REQUEST_TOKEN

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        locale = negotiate(headers.get("accept-language"), self.settings.locale)
        context = set_locale(locale)
        language = REQUEST_LOCALE.set(locale)
        try:
            scheme, _separator, credential = headers.get("authorization", "").partition(" ")
            token = credential.strip() if scheme.lower() == "bearer" else ""
            if self.login is None:
                if not self._local_token_matches(token):
                    response = JSONResponse(status_code=401, headers={"WWW-Authenticate": "Bearer"},
                                            content={"error": {"code": "UNAUTHENTICATED",
                                                               "message": _("Supply the local Agent access token.")}})
                    await response(scope, receive, send)
                    return
            else:
                resource = self.login.config.public_url + PATH
                record = await self.login.tokens.verify(token, resource=resource) if token.startswith(PREFIX) else None
                if record is None:
                    metadata = self.login.config.public_url + "/.well-known/oauth-protected-resource"
                    response = JSONResponse(status_code=401, headers={"WWW-Authenticate":
                                            f'Bearer resource_metadata="{metadata}", scope="decision-layer"'},
                                            content={"error": {"code": "UNAUTHENTICATED",
                                                               "message": _("Connect using OAuth, or supply a personal access token.")}})
                    await response(scope, receive, send)
                    return
                try:
                    await self.login.refresh(record.person())
                except DecisionLayerError as exc:
                    response = JSONResponse(status_code=exc.http_status,
                                            content={"error": {"code": exc.code, "message": exc.message}})
                    await response(scope, receive, send)
                    return
            identity = REQUEST_TOKEN.set(token if self.login else None)
            dispatch = REQUEST_API.set(self.dispatch)
            try:
                await self.app(scope, receive, send)
            finally:
                REQUEST_API.reset(dispatch)
                REQUEST_TOKEN.reset(identity)
        finally:
            REQUEST_LOCALE.reset(language)
            reset_locale(context)

    def _local_token_matches(self, token: str) -> bool:
        if not self.settings.local_mcp_token_file or not token or not token.isascii():
            return False
        try:
            return compare_digest(token, read_local_token(self.settings.local_mcp_token_file))
        except (OSError, ValueError):
            return False


def remote_app(settings: Settings, api: ASGIApp, login=None):
    """Return the MCP route and its server lifespan."""

    from mcp.server.transport_security import TransportSecuritySettings

    from .server import mcp

    if login:
        public = urlsplit(login.config.public_url)
        origins = [f"{public.scheme}://{public.netloc}"]
    else:
        # The installed client connects directly with its local token.
        origins = []
    authorities = [_authority(host) for host in settings.http_allowed_hosts]
    hosts = [pattern for authority in authorities for pattern in (authority, f"{authority}:*")]
    app = mcp.streamable_http_app(
        streamable_http_path=PATH, stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins))
    return _RequireAccessToken(app, settings, api, login), app.router.lifespan_context
