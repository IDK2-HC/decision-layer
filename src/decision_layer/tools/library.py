"""Read deployed tool files and preserve historical DB publications without authoring."""
from __future__ import annotations
from copy import copy
from hashlib import sha256

from ..i18n import _
from ..spaces.models import can_read, platform_admin, require_space, SpaceAccessDenied
from ..team.library import TeamLibrary, InvalidTeamAsset, UnknownTeamAsset


class ToolLibrary(TeamLibrary):
    def __init__(self, *args, local_operator=False):
        super().__init__(*args)
        self.installed = dict(self.registry._methods)

    def is_manager(self, caller, space):
        return platform_admin(caller) or (space is not None and caller.space_roles.get(space) == 'manager')

    async def space(self, caller, space, *, manage=False):
        if space is None:
            if manage and not self.is_manager(caller, None):
                raise SpaceAccessDenied(_('Platform administrator permission is required for common tools.'))
            return
        await super().space(caller, space, manage=manage)

    def visible(self, doc, caller):
        require_space(caller, doc.get('space'))
        if self.is_manager(caller, doc.get('space')) or doc.get('created_by') == caller.subject:
            return doc
        if doc['kind'] in ('skill', 'python') and doc.get('published'):
            hidden = {'content', 'draft_version', 'draft_by', 'proposal_ids', 'review_reason', 'reviewed_by', 'reviewed_by_name', 'title', 'source_method', 'source_version'}
            return {**{k: v for k, v in doc.items() if k not in hidden}, 'status': 'published'}
        if doc['kind'] == 'note' and doc['status'] in ('approved', 'retired'):
            return doc
        raise UnknownTeamAsset(_('Team item not found.'))

    async def bind_groups(self):
        # Group names choose existing DL teams; membership/roles still come from DL.
        spaces = await self.spaces.list()
        for active in self.installed.values():
            for method in getattr(active, 'previous_versions', ()):
                if method.definition_group != active.definition_group:
                    raise InvalidTeamAsset(_('Historical Method has a different access group.'))
        for method in self.installed.values():
            group = getattr(method, 'definition_group', None)
            if group is None:
                continue
            matches = [space.id for space in spaces if any(binding.group == group for binding in space.bindings)]
            if len(matches) != 1:
                raise InvalidTeamAsset(_('Tool group {group} must identify exactly one configured team.', group=group))
            method.manifest.space = matches[0]
            for previous in getattr(method, 'previous_versions', ()):
                previous.manifest.space = matches[0]

    def _python(self, doc, release):
        name, version = release['source_method'], release['source_version']
        base = self.installed.get(name)
        if base is None or base.manifest.implementation != 'python' or base.manifest.space is not None:
            raise InvalidTeamAsset(_('Choose an installed common Python Method.'))
        # Pin the exact installed version; never import submitted source or silently upgrade.
        if base.manifest.version != version:
            base = self.registry._versions.get((name, version))
        if base is None or base.manifest.implementation != 'python' or base.manifest.space is not None:
            raise InvalidTeamAsset(_('The pinned installed Python version is unavailable.'))
        if not base.source_snapshot.available or not base.source_snapshot.files:
            raise InvalidTeamAsset(_('Installed Python source must be available for a team reference.'))
        if release.get('sha256') and release['sha256'] != sha256(''.join(f.sha256 for f in base.source_snapshot.files).encode()).hexdigest():
            raise InvalidTeamAsset(_('Installed Python source no longer matches the reviewed version.'))
        method = copy(base)
        method.manifest = base.manifest.model_copy(deep=True, update={
            'name': doc['name'], 'version': release['version'], 'space': doc.get('space'),
            'label': release['title'], 'source_method': base.ref,
        })
        return method

    def _method(self, doc, release, *, dependencies=True):
        return self._python(doc, release) if doc['kind'] == 'python' else self.parse_skill(release['content'], doc.get('space'), dependencies=dependencies)

    async def restore(self):
        await self.bind_groups()
        # DB publications are historical versions only. Files choose the active version.
        for doc in await self.store.list():
            if doc['kind'] not in ('skill', 'python'):
                continue
            active = self.installed.get(doc['name'])
            if active and active.manifest.space != doc.get('space'):
                raise InvalidTeamAsset(_('A managed tool conflicts with an installed Method.'))
            for release in doc.get('releases', []):
                existing = self.registry._versions.get((doc['name'], release['version']))
                try:
                    method = self._method(doc, release, dependencies=False)
                except InvalidTeamAsset:
                    if doc['kind'] == 'python':
                        continue  # Preserve unavailable code records; do not activate a substitute.
                    raise
                if existing:
                    if existing.manifest.space != doc.get('space'):
                        raise InvalidTeamAsset(_('A managed tool conflicts with an installed Method.'))
                    if doc['kind'] == 'skill' and existing.guide.sha256 != method.guide.sha256:
                        raise InvalidTeamAsset(_('A managed tool version conflicts with installed source.'))
                    continue  # Keep the deployed file and its source path as authority.
                self.registry.register(method, activate=False)

    async def context(self, caller, space):
        await self.space(caller, space)
        return {'space': space, 'notes': [], 'omitted_notes': 0,
                'skills': [{'name': method.manifest.name, 'version': method.manifest.version}
                           for method in self.registry._methods.values()
                           if method.manifest.space == space and method.manifest.implementation == 'skill'
                           and not method.manifest.retired_by],
                'enforcement': 'deployed_tool_versions'}

    async def catalogue(self, caller):
        spaces = [space for space in await self.spaces.list() if can_read(caller, space.id)]
        names = {space.id: space.name for space in spaces}
        docs = {}
        for raw in await self.store.list():
            if raw['kind'] not in ('skill', 'python'):
                continue
            try:
                docs[raw['name']] = self.visible(raw, caller)
            except (UnknownTeamAsset, SpaceAccessDenied):
                continue
        tools = []
        for name, method in sorted(self.registry._methods.items()):
            manifest = method.manifest
            if manifest.retired_by or not can_read(caller, manifest.space):
                continue
            doc = docs.get(name)
            tools.append({'name': name, 'title': manifest.label or manifest.description or name,
                          'space': manifest.space, 'scope_name': names.get(manifest.space),
                          'implementation': manifest.implementation, 'input_origin': method.input_origin,
                          'origin': 'project' if getattr(method, 'definition_path', None) else 'installed',
                          'status': 'published', 'version': manifest.version, 'published_version': manifest.version,
                          'asset': doc, 'manifest': manifest.model_dump(mode='json'), 'availability_error': None,
                          'permissions': {'edit': False, 'submit': False, 'review': False, 'publish': False,
                                          'propose': False, 'audit': bool(doc and (self.is_manager(caller, manifest.space) or doc.get('created_by') == caller.subject))}})
        return {'tools': tools, 'proposals': [], 'management': 'git',
                'scopes': [{'id': None, 'name': 'Common', 'manage': False},
                           *[{'id': space.id, 'name': space.name, 'manage': False} for space in spaces]]}
