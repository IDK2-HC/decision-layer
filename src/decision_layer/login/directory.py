"""Read-only authentik API. Never send its credential to a browser or Cube."""
from __future__ import annotations

from ..i18n import _

from datetime import datetime, timezone
from typing import Any

import httpx
from pydantic import BaseModel, Field

from ..core.errors import DecisionLayerError
from ..settings import DirectorySettings


class DirectoryUnavailable(DecisionLayerError):
    code = "DIRECTORY_UNAVAILABLE"
    http_status = 503


class DirectoryGroup(BaseModel):
    name: str


class DirectoryUser(BaseModel):
    id: int
    username: str
    name: str
    email: str = ""
    active: bool
    groups: list[str] = Field(default_factory=list)


class AuthentikDirectory:
    def __init__(self, settings: DirectorySettings) -> None:
        self.settings = settings
        self.transport: httpx.AsyncBaseTransport | None = None

    async def _get(self, path: str, params: dict | None = None) -> dict[str, Any]:
        if not self.settings.configured:
            raise DirectoryUnavailable(_("Configure DL_AUTHENTIK_URL and DL_AUTHENTIK_API_TOKEN on the server."))
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=False, transport=self.transport) as client:
                response = await client.get(self.settings.url + "/api/v3/core/" + path,
                                            params=params, headers={"Authorization": "Bearer " + self.settings.token})
                response.raise_for_status()
                value = response.json()
                if not isinstance(value, dict):
                    raise ValueError("Expected object")
                return value
        except (httpx.HTTPError, ValueError) as exc:
            # Provider errors may include sensitive user attributes or credentials.
            raise DirectoryUnavailable(_("Could not read the authentik directory. Check its URL, token and view permissions.")) from exc

    @staticmethod
    def user(value: dict) -> DirectoryUser:
        try:
            groups = value["groups_obj"]
            if not isinstance(groups, list) or not all(isinstance(g, dict) and isinstance(g.get("name"), str) for g in groups):
                raise ValueError("Missing group names")
            return DirectoryUser(id=value["pk"], username=value["username"], name=value.get("name") or value["username"],
                                 email=value.get("email") or "", active=value["is_active"],
                                 groups=sorted({g["name"] for g in groups}))
        except (KeyError, TypeError, ValueError) as exc:
            raise DirectoryUnavailable(_("authentik did not return a complete user and group record.")) from exc

    async def get_user(self, user_id: int) -> DirectoryUser:
        return self.user(await self._get(f"users/{int(user_id)}/", {"include_groups": "true", "include_roles": "false"}))

    async def groups(self, *, search: str = "", page: int = 1, name: str | None = None) -> dict:
        params = {"search": search, "page": page, "page_size": 50, "ordering": "name"}
        if name is not None:
            params["name"] = name
        value = await self._get("groups/", params)
        try:
            results = [DirectoryGroup(name=g["name"]).model_dump() for g in value["results"]]
            return self._page(value, results)
        except (KeyError, TypeError, ValueError) as exc:
            raise DirectoryUnavailable(_("authentik returned an incomplete group list.")) from exc

    async def users(self, *, search: str = "", page: int = 1, group: str | None = None) -> dict:
        params = {"search": search, "page": page, "page_size": 50, "ordering": "username", "include_groups": "true", "include_roles": "false"}
        if group is not None:
            params["groups_by_name"] = group
        value = await self._get("users/", params)
        try:
            return self._page(value, [self.user(u).model_dump() for u in value["results"]])
        except (KeyError, TypeError, ValueError) as exc:
            raise DirectoryUnavailable(_("authentik returned an incomplete user list.")) from exc

    @staticmethod
    def _page(value, results) -> dict:
        p = value["pagination"]
        # Follow page numbers on our fixed origin, never upstream next URLs.
        return {"results": results, "page": int(p["current"]), "count": int(p["count"]),
                "has_next": bool(p.get("next")), "checked_at": datetime.now(timezone.utc).isoformat()}

    async def has_group(self, name: str) -> bool:
        page = 1
        while page <= 100:
            result = await self.groups(name=name, page=page)
            if any(g["name"] == name for g in result["results"]):
                return True
            if not result["has_next"]:
                return False
            page += 1
        raise DirectoryUnavailable(_("The group lookup exceeded its page limit."))
