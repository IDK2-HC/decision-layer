/**
 * A Recipe is shown by its title (ADR-170). Versions saved before titles existed fall back to the
 * first sentence of their description (ADR-169), and the generated `name` to the last resort.
 */
type Described = { name: string; title?: string | null; description?: string | null };

function split(text: string) {
  const match = /^(.+?)[.!?。](\s+|$)|^(.+?)\n/s.exec(text);
  const first = (match ? match[1] ?? match[3] : text).trim();
  return { first, rest: match ? text.slice(match[0].length).trim() : "" };
}

export function recipeTitle(recipe: Described, max = 60) {
  if (recipe.title?.trim()) return recipe.title.trim();
  const text = (recipe.description ?? "").trim();
  if (!text) return recipe.name;
  const { first } = split(text);
  return first.length > max ? `${first.slice(0, max - 1)}…` : first;
}

/** The description shown under the title: all of it, or for untitled versions what follows the first sentence. */
export function recipeSummary(recipe: Described, max = 60) {
  const text = (recipe.description ?? "").trim();
  if (recipe.title?.trim()) return text;
  const { first, rest } = split(text);
  return first.length > max ? text : rest;
}
