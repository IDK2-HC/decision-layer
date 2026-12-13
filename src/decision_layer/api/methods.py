"""Methods HTTP routes; analytical work stays in the canonical engine."""
from __future__ import annotations
from fastapi import APIRouter, Depends, Request, Response
from ..core.models import MethodManifest, PlanStep, Result
from ..service import MethodRunRequest
from ..methods.assets import CreateRequest, DraftRequest, MethodWriteRequest, RevisionRequest
from ..methods.base import InputOrigin
from ..core.errors import DecisionLayerError
from ..methods.invocation import invocation_inputs
from .agent import require_agent_execution
from .dependencies import Caller, Creds, MethodViewer, accepted, localized, run_origin, waited
from pydantic import BaseModel, ConfigDict, Field


class MethodSummary(MethodManifest):
    input_origin: InputOrigin


class MethodDescription(MethodSummary):
    has_guide: bool = False


class FormatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=150_000)

def create_router(settings, engine):
    registry = engine.registry
    router = APIRouter()
    @router.get("/methods", response_model=list[MethodSummary])
    async def methods(caller: MethodViewer) -> list[MethodSummary]:
        return [MethodSummary(**localized(m).model_dump(), input_origin=registry.get(m.name).input_origin)
                for m in registry.manifests() if not m.retired_by]

    @router.get("/method-guides/{name}")
    async def authoring_guide(name: str):
        from ..methods.skills import get_authoring_guide
        return get_authoring_guide(name)

    def implementation_of(name, request):
        installed = registry._methods.get(name)
        if installed is not None:
            return installed.manifest.implementation
        draft = request.app.state.method_assets.draft(name)
        if draft is None:
            registry.get(name)  # raises the ordinary unknown-Method error
        return draft["implementation"]

    def permitted(caller, request, name=None, *, execute=False, space=...):
        from .permissions import require_method_authoring
        if space is ...:
            space = request.app.state.method_assets.space_of(name)
        require_method_authoring(settings, caller, space=space, execute=execute)

    def allowed(caller, request, name, *, execute=False):
        try:
            permitted(caller, request, name, execute=execute)
            return True
        except DecisionLayerError:
            return False

    @router.get("/methods:capabilities")
    async def method_capabilities(caller: Caller, request: Request):
        """Return whether the caller may create a Skill or Python Method in any space."""
        from .permissions import method_authoring_enabled
        if not method_authoring_enabled(settings):
            return {"create": False}
        spaces = [None, *(space.id for space in await request.app.state.spaces.list())]
        for space in spaces:
            try:
                permitted(caller, request, space=space)
            except DecisionLayerError:
                continue
            return {"create": True}
        return {"create": False}

    @router.post("/methods", status_code=201)
    async def create_method(req: CreateRequest, caller: Caller, request: Request):
        """Start a new Skill or Python Method as a draft in the caller's team."""
        if req.space and req.space not in {s.id for s in await request.app.state.spaces.list()}:
            from ..spaces.models import UnknownSpace
            raise UnknownSpace("Space not found.")
        permitted(caller, request, space=req.space)
        return request.app.state.method_assets.create(req, caller.subject)

    @router.get("/methods:drafts")
    async def method_drafts(caller: Caller, request: Request):
        """Unpublished drafts the caller may edit, including Methods not yet published."""
        store = request.app.state.method_assets
        if not store.root:
            return []
        return [{key: value for key, value in draft.items() if key not in ("content", "skill_markdown")} for draft in store.drafts()
                if allowed(caller, request, draft["name"])]

    @router.get("/methods/{name}/source")
    async def source(name: str, caller: Caller, request: Request, version: str | None = None):
        store = request.app.state.method_assets
        installed = registry.get(name, version) if version or name in registry._methods else None
        can_edit = version is None and allowed(caller, request, name)
        can_publish = can_edit and (implementation_of(name, request) == "skill" or allowed(caller, request, name, execute=True))
        history = [{key:value for key,value in entry.items() if key in ("version","published_by","published_by_name","published_at","note")}
                   for entry in store.history(name)]
        if installed is None:
            if not can_edit or registry.is_archived(name):
                registry.get(name)
            draft = store.draft(name)
            if draft is None:
                registry.get(name)
            can_write = can_publish and (draft["implementation"] == "skill" or draft.get("authoring") == "plain")
            return {"name": name, "version": None, "implementation": draft["implementation"], "content": None, "code": None,
                    "authoring": draft.get("authoring"),
                    "permissions": {"edit": can_edit, "publish": can_publish, "write": can_write},
                    "draft": draft, "history": history,
                    "space": draft.get("space"), "label": draft.get("label"), "description": draft.get("description")}
        asset = installed
        skill = asset.manifest.implementation == "skill"
        snapshot = None if skill else getattr(asset, "source_snapshot", None)
        registration = getattr(asset, "registration", None)
        managed = any(entry["version"] == asset.manifest.version for entry in history)
        can_write = can_publish and (skill or getattr(asset, "plain_authoring", False)) and not asset.manifest.retired_by
        return {"name":name, "version":asset.manifest.version,"implementation":asset.manifest.implementation,
                "authoring":"plain" if getattr(asset, "plain_authoring", False) else None,
                "data_inputs":asset.manifest.data_inputs,
                "input_origin":asset.input_origin,
                "input_editable":bool(registration),
                "content":asset.source_text if skill else snapshot.editor_content if snapshot else None,
                "skill_markdown":getattr(asset, "skill_markdown", None),
                "code":snapshot, "managed":managed,
                "permissions":{"edit":can_edit,"publish":can_publish,"write":can_write,
                               "archive":can_publish and managed},
                "draft":store.draft(name) if can_edit else None,
                "history":history, "space": asset.manifest.space}

    @router.put("/methods/{name}/source")
    async def write_source(name: str, req: MethodWriteRequest, caller: Caller, request: Request, creds: Creds):
        """Check and activate this exact source as a new immutable version."""
        store = request.app.state.method_assets
        current = registry._methods.get(name)
        draft = store.draft(name) if store.root and not current else None
        previous = store._legacy_publication(name) if store.root and not current else None
        space = (current.manifest.space if current else previous.get("space") if previous
                 else draft["space"] if draft else req.space)
        permitted(caller, request, space=space, execute=req.implementation == "python")
        if not current and not previous and not draft and space and space not in {s.id for s in await request.app.state.spaces.list()}:
            from ..spaces.models import UnknownSpace
            raise UnknownSpace("Space not found.")
        async def verify_review():
            from ..recipes.drift import verify_catalog_review

            provider = request.app.state.provider
            refresh = getattr(provider, "refresh_catalog", None) or provider.discover
            verify_catalog_review(await refresh(creds), req.catalog_review)

        if req.catalog_review:
            await verify_review()
        entry = await store.write_source(name, req, caller.subject, getattr(caller, "name", None),
                                         verify_review=verify_review if req.catalog_review else None)
        return publication(entry)

    @router.delete("/methods/{name}", status_code=204)
    async def archive_method(name: str, caller: Caller, request: Request, base_version: str) -> Response:
        """Archive a managed Method while retaining every pinned version."""
        current = registry.get(name)
        permitted(caller, request, space=current.manifest.space, execute=current.manifest.implementation == "python")
        request.app.state.method_assets.archive(name, base_version, caller.subject)
        return Response(status_code=204)

    @router.put("/methods/{name}/draft")
    async def save_draft(name: str, req: DraftRequest, caller: Caller, request: Request):
        permitted(caller, request, name)
        return request.app.state.method_assets.save(name, req, caller.subject)

    @router.delete("/methods/{name}/draft", status_code=204)
    async def discard_draft(name: str, caller: Caller, request: Request, revision: str):
        """Delete an unpublished draft. Published versions are never removed."""
        permitted(caller, request, name)
        request.app.state.method_assets.discard(name, revision)
        return Response(status_code=204)

    @router.post("/methods/{name}/source:format")
    async def format_source(name: str, req: FormatRequest, caller: Caller, request: Request):
        from starlette.concurrency import run_in_threadpool
        from ..methods.assets import AssetError
        from ..methods.formatting import format_python

        permitted(caller, request, name)
        if implementation_of(name, request) != "python":
            raise AssetError("Formatting is available for Python Methods only")
        content = await run_in_threadpool(format_python, req.content)
        return {"content": content, "changed": content != req.content}

    @router.post("/methods/{name}/draft:check")
    async def check_draft(name: str, req: RevisionRequest, caller: Caller, request: Request):
        python = implementation_of(name, request) == "python"
        permitted(caller, request, name, execute=python)
        if python and not req.reviewed:
            from ..methods.assets import AssetError
            raise AssetError("Review and trust this Python module before executing registration checks")
        return await request.app.state.method_assets.check(name, req.revision)

    def publication(entry):
        return {key: entry[key] for key in ("name", "version", "published_at", "note")}

    @router.post("/methods/{name}/draft:publish")
    async def publish_draft(name: str, req: RevisionRequest, caller: Caller, request: Request):
        permitted(caller, request, name, execute=implementation_of(name, request) == "python")
        entry = request.app.state.method_assets.publish(name, req, caller.subject, getattr(caller, "name", None))
        return publication(entry)

    @router.get("/methods/{name}/guide")
    async def method_guide(name: str, caller: MethodViewer, version: str | None = None):
        from ..methods.registry import InvalidBinding
        guide = getattr(registry.get(name, version), "guide", None)
        if guide is None:
            raise InvalidBinding("This Method does not have a SKILL.md guide")
        return guide

    @router.get("/methods/{name}", response_model=MethodDescription)
    async def method(name: str, caller: MethodViewer, version: str | None = None) -> MethodDescription:
        asset = registry.get(name, version)
        return MethodDescription(**localized(asset.manifest).model_dump(), input_origin=asset.input_origin,
                                 has_guide=hasattr(asset, "guide"))

    @router.post("/methods/{name}:run", dependencies=[Depends(require_agent_execution)], response_model=Result, responses={202: {"description": "still running"}})
    async def method_run(name: str, req: MethodRunRequest, creds: Creds, caller: Caller, request: Request,
                         wait: float | None = None):
        """Ad-hoc Method run, stored as a single-step Run owned by the caller. Answers the Result when it
        finishes within `wait` seconds, else 202 {run_id, poll} — then poll GET /runs/{run_id}/result."""
        bindings = invocation_inputs(registry.get(name, req.method_version).manifest, bindings=req.bindings,
                                     measures=req.measures, dimensions=req.dimensions, entity=req.entity)
        scope = req.scope.as_dict()
        scope["filters"] = [*(scope.get("filters") or []), *[item.model_dump(mode="json") for item in req.filters]]
        run, result = await engine.adhoc(creds, caller, PlanStep(method=name, method_version=req.method_version, bindings=bindings, params=req.params),
                                         scope, wait=waited(settings, wait), origin=run_origin(request), question=req.question, author=req.author, title=req.title)
        return result if result is not None else accepted(run)

    return router
