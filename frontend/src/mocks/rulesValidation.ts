/**
 * Mock of the server's rules validation (`/rules/validate`, `PUT /rules`): real YAML parsing plus a
 * few schema checks, with "line N: …" messages like the backend. Only used by the mock API.
 */
import { LineCounter, isMap, isPair, isScalar, parseDocument, visit, type Node } from "yaml";
import type { RulesValidation } from "../api/types";
import { precheckRules } from "../lib/validation";

const TOP_LEVEL = [
  "version",
  "character",
  "leveling",
  "stats",
  "xp",
  "buffs",
  "quests",
  "streaks",
  "achievements",
];

export function validateRulesText(text: string): RulesValidation {
  const pre = precheckRules(text);
  if (pre.length > 0) return { valid: false, errors: pre };
  const lines = new LineCounter();
  const doc = parseDocument(text, { lineCounter: lines, prettyErrors: false, uniqueKeys: true });
  const lineOf = (node: Node | null | undefined) =>
    node?.range ? `line ${lines.linePos(node.range[0]).line}: ` : "";
  const errors: string[] = doc.errors.map(
    (e) => `line ${lines.linePos(e.pos[0]).line}: ${e.message.split("\n")[0]}`,
  );
  if (errors.length > 0) return { valid: false, errors };

  const root = doc.contents;
  if (!isMap(root)) return { valid: false, errors: ["The rules file must be a mapping of top-level keys."] };
  let version: unknown;
  for (const pair of root.items) {
    const key = isScalar(pair.key) ? String(pair.key.value) : "";
    if (key === "version") version = isScalar(pair.value) ? pair.value.value : undefined;
    else if (!TOP_LEVEL.includes(key))
      errors.push(`${lineOf(pair.key as Node)}${key}: unknown top-level key`);
  }
  if (version === undefined) errors.unshift("version: required (use `version: 1`)");
  else if (version !== 1) errors.unshift(`version: unsupported schema version ${String(version)}`);

  visit(doc, {
    Pair(_, pair) {
      if (!isPair(pair) || !isScalar(pair.key) || !isScalar(pair.value)) return;
      const key = String(pair.key.value);
      const value = pair.value.value;
      if ((key === "target" || key === "multiplier") && typeof value === "number" && value <= 0)
        errors.push(`${lineOf(pair.value)}${key} must be > 0`);
    },
  });
  return { valid: errors.length === 0, errors };
}
