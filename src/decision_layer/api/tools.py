"""Deployed common/team tools and read-only historical asset inspection."""
from fastapi import APIRouter, Request
from ..i18n import _
from .dependencies import Caller, MethodViewer
from ..team.library import UnknownTeamAsset


def create_router():
    router = APIRouter()

    @router.get('/tools')
    async def tools(request: Request, caller: MethodViewer):
        catalog = await request.app.state.team_library.catalogue(caller)
        if request.app.state.settings.deployment_mode == "demo" and any(
            tool["name"] == "journey.adjust_campaign_receipts" for tool in catalog["tools"]
        ):
            catalog["hidden_by_default"] = [
                "analysis.drilldown", "stats.regression_adjustment", "stats.binary_matching",
            ]
        return catalog

    @router.get('/tools/{name}')
    async def tool(name: str, request: Request, caller: MethodViewer):
        catalog = await request.app.state.team_library.catalogue(caller)
        selected = next((t for t in catalog['tools'] if t['name'] == name), None)
        if selected is None:
            raise UnknownTeamAsset(_('Tool not found.'))
        return selected

    @router.get('/tool-assets/{asset_id}')
    async def asset(asset_id: str, request: Request, caller: Caller):
        lib = request.app.state.team_library
        return lib.visible(await lib.get(asset_id), caller)

    @router.get('/tool-assets/{asset_id}/audit')
    async def audit(asset_id: str, request: Request, caller: Caller):
        lib = request.app.state.team_library
        doc = await lib.get(asset_id)
        lib.visible(doc, caller)
        if not lib.is_manager(caller, doc.get('space')) and doc['created_by'] != caller.subject:
            await lib.space(caller, doc.get('space'), manage=True)
        return await lib.store.audit(asset_id)

    @router.get('/tool-proposals/{asset_id}')
    async def proposal(asset_id: str, request: Request, caller: Caller):
        lib = request.app.state.team_library
        doc = lib.visible(await lib.get(asset_id), caller)
        if doc['kind'] not in ('note', 'proposal'):
            raise UnknownTeamAsset(_('Proposal not found.'))
        return doc

    return router
