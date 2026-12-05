"""Operator permissions shared by Method and Recipe resource routes."""

from ..core.errors import DecisionLayerError
from ..core.models import CallerInfo
from ..settings import Settings
from ..spaces.models import require_space


def _is_local_operator(settings: Settings, caller: CallerInfo) -> bool:
    return (
        settings.allow_service_credentials
        and caller.authentication == "local_service"
        and caller.subject in ("service:decision-layer", "service:local-development")
    )


def _is_login_admin(settings: Settings, caller: CallerInfo) -> bool:
    # Shared deployments grant Recipe editing and publication by IdP group (ADR-130).
    return settings.shared and caller.authentication == "login" and caller.role == "admin"


class SourceAdminRequired(DecisionLayerError):
    code = "SOURCE_ADMIN_REQUIRED"
    http_status = 403


class RecipePermissionRequired(DecisionLayerError):
    code = "RECIPE_PERMISSION_REQUIRED"
    http_status = 403


def require_recipe_permission(
    settings: Settings, caller: CallerInfo, *, publish: bool = False, space: str | None = None
) -> None:
    if space is not None:
        require_space(caller, space, manage=True)
        return
    # Explicit local service access belongs to the person operating this runtime.
    # It is never a multi-user identity; shared mode refuses service credentials.
    local_owner = _is_local_operator(settings, caller) or _is_login_admin(settings, caller)
    subjects = (
        settings.recipe_publishers
        if publish
        else (*settings.recipe_editors, *settings.recipe_publishers)
    )
    if not local_owner and caller.subject not in subjects:
        raise RecipePermissionRequired(
            "Recipe publication requires publisher permission."
            if publish
            else "Recipe changes require editor permission."
        )


class MethodPermissionRequired(DecisionLayerError):
    code = "METHOD_PERMISSION_REQUIRED"
    http_status = 403


def require_method_permission(
    settings: Settings, caller: CallerInfo, *, publish: bool = False
):
    local_owner = _is_local_operator(settings, caller)
    subjects = (
        settings.method_publishers
        if publish
        else (*settings.method_editors, *settings.method_publishers)
    )
    if not local_owner and caller.subject not in subjects:
        raise MethodPermissionRequired(
            "Method publication and Python import checks require a Method publisher."
            if publish
            else "Method drafts require a Method editor."
        )


def method_authoring_enabled(settings: Settings) -> bool:
    if not settings.method_assets_dir:
        return False
    return settings.allow_method_editing or (settings.shared and settings.web_authoring)


def require_method_authoring(
    settings: Settings, caller: CallerInfo, *, space: str | None, execute: bool = False
) -> None:
    """Allow team managers to check and publish text Skills.

    Shared Python registration requires a platform administrator. Managed plain
    sources run in the isolated worker. The permission also covers legacy routes.
    """
    from ..spaces.models import platform_admin
    from ..i18n import _

    if not method_authoring_enabled(settings):
        from ..methods.assets import AssetError
        raise AssetError(_("Method editing is disabled by the operator"))
    if platform_admin(caller) or _is_local_operator(settings, caller):
        return
    if not settings.shared:
        require_method_permission(settings, caller, publish=execute)
        return
    if execute:
        raise MethodPermissionRequired(_("Only platform administrators can run or publish Python code."))
    if space is None:
        raise MethodPermissionRequired(_("Only platform administrators can change shared tools."))
    require_space(caller, space, manage=True)
