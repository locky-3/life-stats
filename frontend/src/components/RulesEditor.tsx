import { useEffect, useRef } from "react";
import { basicSetup } from "codemirror";
import { EditorState } from "@codemirror/state";
import { EditorView, keymap } from "@codemirror/view";
import { yaml } from "@codemirror/lang-yaml";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { lintGutter, setDiagnostics } from "@codemirror/lint";
import { tags as t } from "@lezer/highlight";
import { errorsToDiagnostics } from "../lib/rulesDiagnostics";

const theme = EditorView.theme(
  {
    "&": { color: "#efe9f7", backgroundColor: "#0f0c15", fontSize: "13px", height: "100%" },
    ".cm-scroller": { fontFamily: "var(--font-mono)", lineHeight: "1.6" },
    ".cm-content": { caretColor: "#f6dc9b" },
    "&.cm-focused": { outline: "none" },
    "&.cm-focused .cm-cursor": { borderLeftColor: "#f6dc9b" },
    "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection": {
      backgroundColor: "rgb(232 193 112 / 0.28) !important",
    },
    ".cm-gutters": {
      backgroundColor: "#141019",
      color: "#8f86a3",
      border: "none",
      borderRight: "1px solid #3d3354",
    },
    ".cm-activeLine": { backgroundColor: "rgb(255 255 255 / 0.035)" },
    ".cm-activeLineGutter": { backgroundColor: "rgb(232 193 112 / 0.12)", color: "#f6dc9b" },
    ".cm-foldPlaceholder": { backgroundColor: "#2d2640", border: "none", color: "#c9bfdb" },
    ".cm-tooltip": { backgroundColor: "#1a1624", border: "1px solid #5a4b7a", color: "#efe9f7" },
    ".cm-diagnostic-error": { borderLeftColor: "#fb7185" },
    ".cm-lintRange-error": { backgroundImage: "none", textDecoration: "underline wavy #fb7185" },
    ".cm-searchMatch": { backgroundColor: "rgb(125 211 252 / 0.25)" },
    ".cm-panels": { backgroundColor: "#1a1624", color: "#efe9f7" },
  },
  { dark: true },
);

const highlight = HighlightStyle.define([
  { tag: [t.propertyName, t.definition(t.propertyName)], color: "#e8c170" },
  { tag: [t.string, t.special(t.string)], color: "#86efac" },
  { tag: [t.number, t.bool, t.null], color: "#7dd3fc" },
  { tag: t.comment, color: "#9a90ae", fontStyle: "italic" },
  { tag: [t.keyword, t.operator, t.punctuation, t.separator], color: "#c9bfdb" },
  { tag: [t.labelName, t.meta], color: "#f0abfc" },
]);

export function RulesEditor({
  value,
  onChange,
  onSave,
  errors,
  label,
}: {
  value: string;
  onChange: (text: string) => void;
  onSave?: () => void;
  errors: string[];
  label: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const onChangeRef = useRef(onChange);
  const onSaveRef = useRef(onSave);
  useEffect(() => {
    onChangeRef.current = onChange;
    onSaveRef.current = onSave;
  });

  useEffect(() => {
    if (!host.current) return;
    const v = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: value,
        extensions: [
          basicSetup,
          yaml(),
          theme,
          syntaxHighlighting(highlight),
          lintGutter(),
          EditorState.tabSize.of(2),
          EditorView.contentAttributes.of({ "aria-label": label }),
          keymap.of([
            {
              key: "Mod-s",
              preventDefault: true,
              run: () => {
                onSaveRef.current?.();
                return true;
              },
            },
          ]),
          EditorView.updateListener.of((update) => {
            if (update.docChanged) onChangeRef.current(update.state.doc.toString());
          }),
        ],
      }),
    });
    view.current = v;
    return () => {
      v.destroy();
      view.current = null;
    };
    // The editor is created once; later `value` changes are synced by the effect below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // External value changes (load, reset) replace the document.
  useEffect(() => {
    const v = view.current;
    if (!v) return;
    const current = v.state.doc.toString();
    if (current !== value) v.dispatch({ changes: { from: 0, to: current.length, insert: value } });
  }, [value]);

  useEffect(() => {
    const v = view.current;
    if (!v) return;
    v.dispatch(setDiagnostics(v.state, errorsToDiagnostics(v.state, errors)));
  }, [errors]);

  return (
    <div
      ref={host}
      data-testid="rules-editor"
      className="h-full min-h-[24rem] overflow-hidden rounded-lg border border-rim"
    />
  );
}
