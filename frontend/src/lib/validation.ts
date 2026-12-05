import type { ManualEntryIn, MetricKindInfo } from "../api/types";
import { localInputToISO } from "./format";

export const CUSTOM_KIND_RE = /^custom\.[a-z0-9][a-z0-9_]{0,62}$/;
export const NOTE_MAX = 500;

export interface ManualEntryForm {
  kind: string;
  customName: string;
  value: string;
  unit: string;
  ts: string; // datetime-local value, "" = now
  endTs: string; // datetime-local value, "" = none
  note: string;
}

export type ManualEntryErrors = Partial<Record<keyof ManualEntryForm, string>>;

export const CUSTOM_OPTION = "__custom__";

/** Validates the manual-entry form and builds the `ManualEntryIn` payload when it is valid. */
export function validateManualEntry(
  form: ManualEntryForm,
  kinds: MetricKindInfo[],
): { errors: ManualEntryErrors; payload: ManualEntryIn | null } {
  const errors: ManualEntryErrors = {};
  let kind = form.kind;
  let unit: string | null = form.unit.trim() || null;

  if (!kind) {
    errors.kind = "Choose what you are logging.";
  } else if (kind === CUSTOM_OPTION) {
    const name = form.customName.trim().toLowerCase();
    kind = `custom.${name}`;
    if (!name) errors.customName = "Name your custom metric.";
    else if (!CUSTOM_KIND_RE.test(kind))
      errors.customName =
        "Use lowercase letters, digits and underscores (max 63), starting with a letter or digit.";
    if (!unit) errors.unit = "Custom metrics need a unit.";
  } else {
    const info = kinds.find((k) => k.id === kind);
    if (!info) errors.kind = "Unknown metric kind.";
    else if (unit && unit !== info.unit) errors.unit = `${info.id} is measured in ${info.unit}.`;
    if (info) unit = info.unit;
  }

  const raw = form.value.trim().replace(",", ".");
  const value = Number(raw);
  if (!raw) errors.value = "Enter a value.";
  else if (!Number.isFinite(value)) errors.value = "Enter a number.";
  else if (value < 0 && kind !== "temperature") errors.value = "Value can't be negative.";
  else if (kind === "mood" && (value < 1 || value > 5)) errors.value = "Mood is a score from 1 to 5.";

  let ts: string | null = null;
  if (form.ts) {
    ts = localInputToISO(form.ts);
    if (!ts) errors.ts = invalidTimeMessage(form.ts);
    else if (new Date(ts).getTime() > Date.now() + 5 * 60_000) errors.ts = "That's in the future.";
  }
  let endTs: string | null = null;
  if (form.endTs) {
    endTs = localInputToISO(form.endTs);
    if (!endTs) errors.endTs = invalidTimeMessage(form.endTs);
    else if (ts && new Date(endTs) < new Date(ts)) errors.endTs = "End must be after the start.";
  }

  const note = form.note.trim();
  if (note.length > NOTE_MAX) errors.note = `Keep notes under ${NOTE_MAX} characters.`;

  if (Object.keys(errors).length > 0) return { errors, payload: null };
  return {
    errors,
    payload: {
      kind,
      value,
      unit,
      ts,
      end_ts: endTs,
      note: note || null,
    },
  };
}

function invalidTimeMessage(value: string): string {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/.test(value) && !Number.isNaN(new Date(value).getTime())
    ? "This time does not exist here (clocks skip it for daylight saving). Pick another time."
    : "Invalid date/time.";
}

/** Server cap on `RulesIn.text` (pydantic `max_length`, counted in code points). */
export const RULES_MAX_CHARS = 200_000;

/**
 * The only client-side gate before rules go to the server, which owns YAML parsing and validation.
 * It blocks just what the server would reject whatever the YAML says: empty text and the size cap.
 * Any other syntax (quoted keys, flow style, anchors, …) is left to `/rules/validate` and `PUT /rules`.
 */
export function precheckRules(text: string): string[] {
  if (!text.trim()) return ["The rules file is empty."];
  const chars = [...text].length;
  if (chars > RULES_MAX_CHARS)
    return [`Rules text is ${chars.toLocaleString("en-US")} characters; the limit is 200,000.`];
  return [];
}
