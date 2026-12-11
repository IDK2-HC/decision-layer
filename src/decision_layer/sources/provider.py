"""Provider facade that applies the current source settings per request."""
from __future__ import annotations
from contextvars import ContextVar

from ..semantic.providers.cube.client import CubeClient
from ..semantic.provider import SemanticProvider
from ..semantic.providers.cube.provider import PAGE_SIZE, CubeProvider
from .config import SourceConfigManager


def make_provider(name: str, url: str, instance: str, environment_id: int | None = None, *,
                  max_rows_per_query: int = PAGE_SIZE):
    if name == "cube":
        return CubeProvider(CubeClient(url), instance, page_size=max_rows_per_query)
    raise ValueError(f"Unsupported semantic provider: {name}. This release supports Cube only.")


class ConfiguredSemanticProvider:

    def __init__(self, manager: SourceConfigManager) -> None:
        self.manager = manager
        self._providers = {}
        self._bound = ContextVar("semantic_provider", default=None)

    def _for_source(self, source) -> SemanticProvider:
        page_size = self.manager.settings.cube_max_rows_per_query
        key = (source.provider, source.api_url, source.instance, source.environment_id, page_size)
        if key not in self._providers:
            self._providers[key] = make_provider(*key[:-1], max_rows_per_query=page_size)
        return self._providers[key]

    def bind(self, source):
        self._bound.set(self._for_source(source))

    @property
    def name(self):
        return self._bound.get().name if self._bound.get() else self.manager.current_provider

    @property
    def instance(self) -> str:
        return self._bound.get().instance if self._bound.get() else self.manager.current_instance

    def _current_provider(self) -> SemanticProvider:
        return self._bound.get() or make_provider(
            self.name, "http://localhost", self.instance,
            max_rows_per_query=self.manager.settings.cube_max_rows_per_query,
        )

    def capabilities(self):
        return self._current_provider().capabilities()

    @property
    def identity_mode(self):
        return self._current_provider().identity_mode

    async def _provider(self) -> SemanticProvider:
        if self._bound.get() is not None:
            return self._bound.get()
        return self._for_source(await self.manager.effective(resolve_secret=False))

    async def discover(self, credentials):
        return await (await self._provider()).discover(credentials)

    async def refresh_catalog(self, credentials):
        provider = await self._provider()
        return await getattr(provider, "refresh_catalog", provider.discover)(credentials)

    async def resolve(self, refs, credentials):
        return await (await self._provider()).resolve(refs, credentials)

    async def validate_dataset(self, spec, credentials):
        return await (await self._provider()).validate_dataset(spec, credentials)

    async def execute(self, spec, credentials, *, with_sql=False):
        return await (await self._provider()).execute(spec, credentials, with_sql=with_sql)


ConfiguredCubeProvider = ConfiguredSemanticProvider
