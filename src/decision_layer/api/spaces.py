"""Space administration and account checks. All surfaces use these REST rules."""
from __future__ import annotations

from ..i18n import _

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict

from ..core.errors import DecisionLayerError
from ..spaces.models import Space, SpaceEdit, SpaceAccessDenied, UnknownSpace, platform_admin, require_space, role_for
from .dependencies import Caller, Creds


class InvalidDirectoryGroup(DecisionLayerError):
    code = "INVALID_DIRECTORY_GROUP"
    http_status = 422


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["read", "manage"] = "read"


def create_router() -> APIRouter:
    router = APIRouter()

    def shared(request):
        if not request.app.state.settings.shared:
            raise SpaceAccessDenied(_("Space administration requires a shared deployment."))
        return request.app.state.login

    def admin(request, caller):
        login = shared(request)
        if not platform_admin(caller):
            raise SpaceAccessDenied(_("Platform administrator permission is required."))
        return login

    async def space(request, space_id):
        found = next((s for s in await request.app.state.spaces.list() if s.id == space_id), None)
        if found is None:
            raise UnknownSpace(_("Space not found."))
        return found

    @router.get("/admin/directory/status")
    async def status(request: Request, caller: Caller):
        login = shared(request)
        return {"configured": login.settings.directory.configured, "platform_admin": platform_admin(caller),
                "cube_groups_mode": login.config.cube_groups_mode,
                "membership_source": "authentik_live" if login.settings.directory.configured else "oidc_session",
                "user_id_claim": login.settings.directory.user_id_claim}

    @router.get("/admin/directory/groups")
    async def groups(request: Request, caller: Caller, search: str = Query("", max_length=150), page: int = Query(1, ge=1, le=10000)):
        login = admin(request, caller)
        return await login.directory.groups(search=search, page=page)

    @router.get("/admin/directory/users")
    async def users(request: Request, caller: Caller, search: str = Query("", max_length=150),
                    group: str | None = Query(None, max_length=150), page: int = Query(1, ge=1, le=10000)):
        login = admin(request, caller)
        return await login.directory.users(search=search, page=page, group=group)

    @router.get("/spaces")
    async def list_spaces(request: Request, caller: Caller):
        shared(request)
        return [s for s in await request.app.state.spaces.list() if platform_admin(caller) or s.id in caller.space_roles]

    async def save(request, caller, edit, previous=None):
        login = shared(request)
        for binding in edit.bindings:
            if not await login.directory.has_group(binding.group):
                raise InvalidDirectoryGroup(_("Group does not exist in authentik: {group}", group=binding.group))
        now = datetime.now(timezone.utc).isoformat()
        saved = Space(**{**edit.model_dump(), "id": previous.id if previous else uuid4().hex,
                         "revision": edit.revision + 1, "updated_at": now, "updated_by": caller.subject})
        event = {"space_id": saved.id, "at": now, "actor": caller.subject, "actor_name": caller.name, "actor_groups": caller.idp_groups,
                 "before": previous.model_dump(mode="json") if previous else None, "after": saved.model_dump(mode="json")}
        await request.app.state.spaces.save(saved, edit.revision, event)
        return saved

    @router.post("/spaces", response_model=Space, status_code=201)
    async def create_space(edit: SpaceEdit, request: Request, caller: Caller):
        admin(request, caller)
        if edit.revision != 0:
            raise InvalidDirectoryGroup(_("A new space must use revision 0."))
        return await save(request, caller, edit)

    @router.get("/spaces/{space_id}", response_model=Space)
    async def get_space(space_id: str, request: Request, caller: Caller):
        shared(request)
        require_space(caller, space_id)
        return await space(request, space_id)

    @router.put("/spaces/{space_id}", response_model=Space)
    async def edit_space(space_id: str, edit: SpaceEdit, request: Request, caller: Caller):
        # Delegating who may manage a scope is a platform operation; space managers
        # manage its analytical assets, never their own authorization boundary.
        admin(request, caller)
        previous = await space(request, space_id)
        if edit.revision < 1:
            raise InvalidDirectoryGroup(_("Send the current space revision."))
        return await save(request, caller, edit, previous)

    @router.get("/spaces/{space_id}/audit")
    async def audit(space_id: str, request: Request, caller: Caller):
        shared(request)
        require_space(caller, space_id, manage=True)
        await space(request, space_id)
        return await request.app.state.spaces.audit(space_id)

    @router.get("/spaces/{space_id}/members")
    async def members(space_id: str, request: Request, caller: Caller, group: str,
                      page: int = Query(1, ge=1, le=10000)):
        login = shared(request)
        require_space(caller, space_id, manage=True)
        current = await space(request, space_id)
        if group not in {b.group for b in current.bindings}:
            raise SpaceAccessDenied(_("Choose a group assigned to this space."))
        result = await login.directory.users(group=group, page=page)
        # Do not reveal memberships in unrelated spaces to a space manager.
        if not platform_admin(caller):
            allowed = {b.group for b in current.bindings}
            for user in result["results"]:
                user["groups"] = [g for g in user["groups"] if g in allowed]
        return result

    def assessment(current, groups, is_admin, active=True):
        role = role_for(current, groups) if active else None
        return {"space_id": current.id, "space_name": current.name, "role": role,
                "platform_admin": bool(is_admin and active),
                "read": bool(active and (is_admin or role)), "manage": bool(active and (is_admin or role == "manager")),
                "matched_groups": [b.group for b in current.bindings if b.group in groups] if active else []}

    @router.get("/admin/permissions/users/{user_id}")
    async def preview(user_id: int, request: Request, caller: Caller):
        login = admin(request, caller)
        user = await login.directory.get_user(user_id)
        app_role = await login.current_role(user.groups) if user.active else None
        return {"mode": "preview", "user": user, "login_allowed": bool(app_role),
                "cube_groups": user.groups if user.active and app_role else [],
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "spaces": [assessment(s, user.groups, app_role == "admin", user.active) for s in await request.app.state.spaces.list()]}

    @router.get("/me/permissions")
    async def own_permissions(request: Request, caller: Caller):
        if not request.app.state.settings.shared:
            return {"mode": "authenticated", "caller": caller, "membership_source": "provider",
                    "checked_at": datetime.now(timezone.utc).isoformat(), "spaces": []}
        login = shared(request)
        return {"mode": "authenticated", "caller": caller, "membership_source": "authentik_live" if login.settings.directory.configured else "oidc_session",
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "spaces": [assessment(s, caller.idp_groups, platform_admin(caller)) for s in await request.app.state.spaces.list()
                           if platform_admin(caller) or s.id in caller.space_roles]}

    @router.post("/spaces/{space_id}/permissions:check")
    async def check(space_id: str, body: CheckRequest, request: Request, caller: Caller):
        shared(request)
        require_space(caller, space_id, manage=body.action == "manage")
        current = await space(request, space_id)
        return {"allowed": True, "action": body.action, "subject": caller.subject,
                **assessment(current, caller.idp_groups, platform_admin(caller))}

    @router.post("/me/permissions:test-cube")
    async def test_cube(request: Request, caller: Caller, creds: Creds):
        shared(request)
        catalog = await request.app.state.provider.discover(creds)
        return {"subject": caller.subject, "cube_groups": caller.groups, "visible_objects": len([o for o in catalog.objects if o.public]),
                "checked_at": datetime.now(timezone.utc).isoformat()}

    return router
