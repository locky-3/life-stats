import type { EditorState } from "@codemirror/state";
import type { Diagnostic } from "@codemirror/lint";

/** Map "line N: message" errors to editor diagnostics. Other errors are only listed below the editor. */
export function errorsToDiagnostics(state: EditorState, errors: string[]): Diagnostic[] {
  const out: Diagnostic[] = [];
  for (const message of errors) {
    const m = /\bline (\d+)\b/i.exec(message);
    if (!m) continue;
    const n = Number(m[1]);
    if (n < 1 || n > state.doc.lines) continue;
    const line = state.doc.line(n);
    out.push({ from: line.from, to: Math.max(line.from, line.to), severity: "error", message });
  }
  return out;
}
