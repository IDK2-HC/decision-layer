import type { InputOrigin, MethodManifest } from './api';
import type { TeamAsset } from './team';

export interface ToolRelease { version: string; content?: string | null; published_at?: string | null; published_by_name?: string; source_method?: string; source_version?: string }
export interface ToolAsset extends Omit<TeamAsset, 'kind' | 'space' | 'published' | 'releases'> {
  published?: ToolRelease | null; releases?: ToolRelease[];
  kind: 'skill' | 'python' | 'proposal' | 'note'; space: string | null;
  target_method?: string; target_version?: string; applied_version?: string | null;
  draft_asset_id?: string; source_method?: string; source_version?: string;
  permissions?: { manage: boolean; audit: boolean };
  legacy_status?: string; origin?: string;
}
export interface Tool {
  name: string; title: string; implementation: 'skill' | 'python'; space: string | null;
  scope_name?: string; origin: string; status: string; version: string; published_version?: string | null;
  availability_error?: string | null;
  input_origin?: InputOrigin;
  manifest: MethodManifest | null; asset: ToolAsset | null;
  permissions: { edit: boolean; submit: boolean; review: boolean; publish: boolean; propose: boolean; audit: boolean };
}
export interface ToolScope { id: string | null; name: string; manage: boolean }
export interface ToolCatalogue { tools: Tool[]; proposals: ToolAsset[]; scopes: ToolScope[]; hidden_by_default?: string[] }
export const stateLabels: Record<string, string> = {
  unavailable: 'Unavailable', draft: 'Draft', in_review: 'Awaiting review', pending: 'Awaiting review', approved: 'Approved',
  rejected: 'Rejected', published: 'Published', applied: 'Applied', retired: 'Retired',
};
