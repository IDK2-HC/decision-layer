import type { SemanticObject } from "./api";

// Runs keep provider://instance/model/member even after a catalog changes.
export function semanticName(ref: string | undefined | null, catalog: ReadonlyMap<string, SemanticObject>): string | undefined {
  if (!ref) return undefined;
  const title = catalog.get(ref)?.title;
  if (title) return title;
  const member = /^(?!https?:)[a-z][a-z0-9_-]*:\/\/[\w.-]+\/(\w+)\/(\w+)$/.exec(ref);
  return member ? `${member[1]}.${member[2]}` : undefined;
}
