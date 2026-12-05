"""Small collaboration scope; group names come from authentik."""
from __future__ import annotations

from ..i18n import _

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from ..core.errors import DecisionLayerError
from ..core.models import CallerInfo


class SpaceAccessDenied(DecisionLayerError):
    code = "SPACE_ACCESS_DENIED"
    http_status = 403


class SpaceConflict(DecisionLayerError):
    code = "SPACE_CONFLICT"
    http_status = 409


class UnknownSpace(DecisionLayerError):
    code = "UNKNOWN_SPACE"
    http_status = 404


class GroupBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group: str = Field(min_length=1, max_length=150)
    role: Literal["member", "manager"]

    @field_validator("group")
    @classmethod
    def exact_name(cls, value):
        if value != value.strip():
            raise ValueError("Use the exact authentik group name")
        return value


class SpaceEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    bindings: list[GroupBinding] = Field(min_length=1, max_length=100)
    revision: int = Field(default=0, ge=0)

    @field_validator("name")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Space name must not be blank")
        return value.strip()

    @model_validator(mode="after")
    def distinct(self):
        if len({b.group for b in self.bindings}) != len(self.bindings):
            raise ValueError("Each group has one role per space")
        if not any(b.role == "manager" for b in self.bindings):
            raise ValueError("Choose at least one manager group")
        return self


class Space(SpaceEdit):
    id: str
    updated_at: str
    updated_by: str


def platform_admin(caller: CallerInfo) -> bool:
    return caller.authentication == "login" and caller.role == "admin"


def role_for(space: Space, groups: list[str]) -> str | None:
    matches = {b.role for b in space.bindings if b.group in groups}
    return "manager" if "manager" in matches else "member" if "member" in matches else None


def require_space(caller: CallerInfo, space: str | None, *, manage: bool = False) -> None:
    if space is None:
        return
    if platform_admin(caller):
        return
    role = caller.space_roles.get(space) if caller.authentication == "login" else None
    if role == "manager" or (role == "member" and not manage):
        return
    raise SpaceAccessDenied(_("Space manager permission is required.") if manage else _("You do not have access to this space."))


def can_read(caller: CallerInfo, space: str | None) -> bool:
    return space is None or platform_admin(caller) or (caller.authentication == "login" and space in caller.space_roles)
