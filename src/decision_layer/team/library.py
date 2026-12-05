"""Read-only access to historical team assets and their immutable sources."""
from __future__ import annotations

from ..i18n import _

import asyncio
import re


from ..core.errors import DecisionLayerError
from ..methods.skills import SkillMethod
from ..spaces.models import require_space, platform_admin


class InvalidTeamAsset(DecisionLayerError):
    code = 'INVALID_TEAM_ASSET'
    http_status = 422


class UnknownTeamAsset(DecisionLayerError):
    code = 'UNKNOWN_TEAM_ASSET'
    http_status = 404


class TeamLibrary:
    def __init__(self, store, spaces, registry, runs):
        self.store, self.spaces, self.registry, self.runs = store, spaces, registry, runs
        self.lock = asyncio.Lock()

    async def space(self, caller, space, *, manage=False):
        require_space(caller, space, manage=manage)
        if not any(s.id == space for s in await self.spaces.list()):
            raise UnknownTeamAsset(_('Space not found.'))

    async def get(self, asset_id):
        doc = next((d for d in await self.store.list() if d['id'] == asset_id), None)
        if doc is None:
            raise UnknownTeamAsset(_('Team item not found.'))
        return doc

    def is_manager(self, caller, space):
        return platform_admin(caller) or caller.space_roles.get(space) == 'manager'

    def visible(self, doc, caller):
        require_space(caller, doc['space'])
        manager = self.is_manager(caller, doc['space'])
        if doc['kind'] == 'skill' and not manager:
            if not doc.get('published'):
                raise UnknownTeamAsset(_('Team item not found.'))
            return {**{k: v for k, v in doc.items() if k not in ('content', 'draft_version', 'draft_by')}, 'status': 'published'}
        if doc['kind'] == 'note' and doc['status'] not in ('approved', 'retired') and not manager and doc['created_by'] != caller.subject:
            raise UnknownTeamAsset(_('Team item not found.'))
        return doc

    async def list(self, caller, space):
        await self.space(caller, space)
        values = []
        for doc in await self.store.list():
            if doc['space'] != space:
                continue
            try:
                values.append(self.visible(doc, caller))
            except UnknownTeamAsset:
                continue
        return sorted(values, key=lambda d: d['updated_at'], reverse=True)

    def parse_skill(self, content, space, *, dependencies=True):
        if len(content.encode()) > 50000:
            raise InvalidTeamAsset(_('Skill Markdown exceeds 50 KB.'))
        try:
            method = SkillMethod(content)
            if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,119}", method.manifest.name):
                raise ValueError(_("Use a lowercase dotted Skill name, such as marketing.receipts_review."))
            from ..methods.registry import MethodRegistry
            MethodRegistry().register(method)
            if not method.manifest.agent_executable:
                raise ValueError(_('Team Skills must declare query_execution: true.'))
            for name in method.guide.suggested_methods if dependencies else []:
                other = self.registry.plannable(name).manifest
                if other.space and other.space != space:
                    raise ValueError(_('A team Skill cannot reference another space.'))
            method.manifest.space = space
            return method
        except (ValueError, KeyError, DecisionLayerError) as exc:
            raise InvalidTeamAsset(_('Invalid Skill Markdown: {detail}', detail=str(exc))) from exc
