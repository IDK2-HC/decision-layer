"""FastAPI assembly and lifecycle. Routes live beside this file by resource."""

from __future__ import annotations
from contextlib import asynccontextmanager
from fastapi import FastAPI
from .. import __version__
from ..core.models import CallerInfo
from ..semantic.provider import SemanticProvider
from ..sources.config import SourceConfigManager
from ..sources.provider import ConfiguredSemanticProvider
from ..sources.store import open_source_store
from ..recipes.loader import RecipeStore
from ..runs.engine import RunEngine
from ..runs.jobs import JobRunner
from ..runs.store import RunStore, open_store
from ..settings import Settings
from .dependencies import Caller
from .http import install_http_handlers


def create_app(
    settings: Settings | None = None,
    provider: SemanticProvider | None = None,
    store: RunStore | None = None,
    recipes: RecipeStore | None = None,
) -> FastAPI:
    settings = settings or Settings()
    settings.validate_deployment()
    from ..spaces.store import open_space_store
    spaces = open_space_store(settings.database_url)
    source_manager = SourceConfigManager(
        open_source_store(settings.database_url), settings
    )
    provider = provider or ConfiguredSemanticProvider(source_manager)
    from ..methods.loading import configured_registry

    registry = configured_registry(settings)
    from ..methods.assets import MethodAssets

    from .permissions import method_authoring_enabled
    # Shared deployments activate Web publications only when Web authoring is on.
    assets = MethodAssets(settings.method_assets_dir, registry,
                          activate_publications=not settings.shared or method_authoring_enabled(settings))
    recipes = recipes or RecipeStore(
        settings.recipes_dir, provider.name, provider.instance, registry=registry
    )
    recipes.registry = registry
    engine = RunEngine(
        provider,
        recipes,
        store or open_store(settings.database_url),
        jobs=JobRunner(settings.job_workers),
        policy=settings.execution_policy,
        registry=registry,
    )
    from ..tools.library import ToolLibrary
    from ..team.store import open_asset_store
    library = ToolLibrary(open_asset_store(settings.database_url), spaces, registry, engine,
                          local_operator=not settings.shared and settings.allow_service_credentials)
    engine.team_library = library

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await source_manager.effective(resolve_secret=False)
        await library.restore()
        await engine.recover()
        yield
        engine.jobs.shutdown()

    shared = {}
    if settings.shared:
        from fastapi import Depends
        from ..login import require_login

        # No anonymous routes or schema browsing on a shared deployment (ADR-130).
        shared = {"dependencies": [Depends(require_login)], "docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(title="Decision Layer", version=__version__, lifespan=lifespan, **shared)

    install_http_handlers(app, settings)
    if settings.shared:
        from ..login import Login
        from ..login.routes import create_router as login_router

        app.state.login = Login(settings, spaces=spaces)
        app.include_router(login_router(app.state.login))
    app.state.method_assets = assets
    app.state.settings = settings
    app.state.provider = provider
    app.state.source_manager = source_manager
    app.state.spaces = spaces
    app.state.team_library = library
    from .team import create_router as team_router
    app.include_router(team_router())
    from .tools import create_router as tools_router
    app.include_router(tools_router())
    from .spaces import create_router as spaces_router
    app.include_router(spaces_router())

    @app.get("/health")
    async def health() -> dict:
        await source_manager.effective(resolve_secret=False)
        return {
            "status": "ok",
            "version": __version__,
            "provider": provider.name,
            "instance": provider.instance,
        }

    @app.get("/me", response_model=CallerInfo)
    async def me(caller: Caller) -> CallerInfo:
        """The identity runs are stored under for this caller."""
        return caller

    from .sources import create_router as sources_router

    app.include_router(sources_router(settings, provider, source_manager))
    from .semantic import create_router as semantic_router

    app.include_router(semantic_router(provider))
    from .methods import create_router as methods_router

    app.include_router(methods_router(settings, engine))
    from .recipes import create_router as recipes_router

    app.include_router(recipes_router(settings, provider, recipes, engine))
    from .runs import create_router as runs_router

    app.include_router(runs_router(settings, provider, recipes, engine))
    return app


app = create_app()
