"""Read historical team records and deployed team context."""
from fastapi import APIRouter, Request
from .dependencies import Caller


def create_router():
    router = APIRouter()

    @router.get('/spaces/{space_id}/assets')
    async def list_assets(space_id: str, request: Request, caller: Caller):
        return await request.app.state.team_library.list(caller, space_id)

    @router.get('/spaces/{space_id}/context')
    async def context(space_id: str, request: Request, caller: Caller):
        return await request.app.state.team_library.context(caller, space_id)

    @router.get('/team-assets/{asset_id}')
    async def asset(asset_id: str, request: Request, caller: Caller):
        lib = request.app.state.team_library
        return lib.visible(await lib.get(asset_id), caller)

    @router.get('/team-assets/{asset_id}/audit')
    async def audit(asset_id: str, request: Request, caller: Caller):
        lib = request.app.state.team_library
        doc = await lib.get(asset_id)
        await lib.space(caller, doc['space'], manage=True)
        return await lib.store.audit(asset_id)

    return router
