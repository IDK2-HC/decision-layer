import type { MethodManifest } from "../../lib/api";
import type { ToolCatalogue } from "../../lib/tools";

/** Match the installed-tools API for Method list/detail tests. */
export function toolCatalogue(
  manifests: (Pick<MethodManifest, "name" | "version"> & Partial<MethodManifest>)[],
): ToolCatalogue {
  return {
    tools: manifests.map(manifest => ({
      name: manifest.name,
      title: manifest.label || manifest.name,
      implementation: manifest.implementation === "skill" ? "skill" : "python",
      space: manifest.space || null,
      scope_name: manifest.space || undefined,
      origin: "fixture",
      status: "published",
      version: manifest.version,
      published_version: manifest.version,
      manifest: manifest as MethodManifest,
      asset: null,
      permissions: { edit: false, submit: false, review: false, publish: false, propose: false, audit: false },
    })),
    proposals: [],
    scopes: [...new Set(manifests.map(manifest => manifest.space || null))]
      .map(id => ({ id, name: id || "Common", manage: false })),
  };
}
