import type { CallerInfo } from "./api";
export type SpaceRole = "member" | "manager";
export interface GroupBinding { group: string; role: SpaceRole }
export interface Space { id: string; name: string; bindings: GroupBinding[]; revision: number; updated_at: string; updated_by: string }
export interface DirectoryUser { id: number; username: string; name: string; email: string; active: boolean; groups: string[] }
export interface DirectoryPage<T> { results: T[]; page: number; count: number; has_next: boolean; checked_at: string }
export interface DirectoryStatus { configured: boolean; platform_admin: boolean; cube_groups_mode: "identity" | "legacy"; membership_source: "authentik_live" | "oidc_session" }
export interface SpacePermission { space_id: string; space_name: string; role: SpaceRole | null; platform_admin: boolean; read: boolean; manage: boolean; matched_groups: string[] }
export interface OwnPermissions { caller: CallerInfo; membership_source: string; checked_at: string; spaces: SpacePermission[] }
export interface PermissionPreview { user: DirectoryUser; login_allowed: boolean; cube_groups: string[]; checked_at: string; spaces: SpacePermission[] }
