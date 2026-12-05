import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, errorMessage } from "../api/client";
import { queryKeys, useInvalidateGame, useRules } from "../api/hooks";
import type { RulesValidation } from "../api/types";
import { CheckIcon, RefreshIcon, ScrollIcon } from "../components/Icons";
import { ErrorPanel, LoadingPanel } from "../components/QueryState";
import { RulesEditor } from "../components/RulesEditor";
import { precheckRules } from "../lib/validation";

type Feedback =
  | { kind: "idle" }
  | { kind: "valid"; message: string }
  | { kind: "invalid"; errors: string[]; title: string }
  | { kind: "saved" };

export default function RulesPage() {
  const rules = useRules();
  const qc = useQueryClient();
  const invalidateGame = useInvalidateGame();
  const [loaded, setLoaded] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [feedback, setFeedback] = useState<Feedback>({ kind: "idle" });

  useEffect(() => {
    if (rules.data && loaded === null) {
      setLoaded(rules.data.text);
      setText(rules.data.text);
    }
  }, [rules.data, loaded]);

  const dirty = loaded !== null && text !== loaded;

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const fromError = (err: unknown, title: string): Feedback =>
    err instanceof ApiError && err.errors.length > 0
      ? { kind: "invalid", title, errors: err.errors }
      : { kind: "invalid", title, errors: [errorMessage(err)] };

  const validate = useMutation({
    mutationFn: (body: string) => api.validateRules(body),
    onSuccess: (res: RulesValidation) =>
      setFeedback(
        res.valid
          ? { kind: "valid", message: "Looks good! The rules are valid." }
          : { kind: "invalid", title: "The rules have problems", errors: res.errors },
      ),
    onError: (err) => setFeedback(fromError(err, "Validation failed")),
  });

  const save = useMutation({
    mutationFn: (body: string) => api.saveRules(body),
    onSuccess: (res: RulesValidation, body) => {
      if (!res.valid) {
        setFeedback({ kind: "invalid", title: "Not saved: the rules have problems", errors: res.errors });
        return;
      }
      setLoaded(body);
      qc.setQueryData(queryKeys.rules, (old: { path: string } | undefined) => ({
        path: old?.path ?? "",
        text: body,
      }));
      setFeedback({ kind: "saved" });
      void invalidateGame();
    },
    onError: (err) => setFeedback(fromError(err, "Not saved: the rules have problems")),
  });

  const runLocalChecks = (): boolean => {
    const problems = precheckRules(text);
    if (problems.length > 0) {
      setFeedback({ kind: "invalid", title: "Fix these before sending", errors: problems });
      return false;
    }
    return true;
  };

  const onValidate = () => {
    if (runLocalChecks()) validate.mutate(text);
  };
  const onSave = () => {
    if (!save.isPending && runLocalChecks()) save.mutate(text);
  };
  const onReset = () => {
    if (loaded !== null) setText(loaded);
    setFeedback({ kind: "idle" });
  };

  if (rules.isPending) return <LoadingPanel label="Loading rules…" rows={8} />;
  if (rules.isError) return <ErrorPanel error={rules.error} onRetry={() => void rules.refetch()} />;

  const busy = validate.isPending || save.isPending;
  const errors = feedback.kind === "invalid" ? feedback.errors : [];

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-3xl font-bold">
            <ScrollIcon className="text-gold" aria-hidden="true" /> Rules of the realm
          </h1>
          <p className="max-w-2xl text-sm text-ink-soft">
            Stats, XP, buffs, quests and achievements are defined in YAML. Saving recomputes your whole
            history with the new rules. File: <code className="font-mono text-ink">{rules.data.path}</code>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {dirty ? (
            <span className="chip border-ember/50 bg-ember/10 text-ember" data-testid="rules-dirty">
              Unsaved changes
            </span>
          ) : null}
          <button
            type="button"
            className="btn btn-ghost"
            onClick={onReset}
            disabled={!dirty || busy}
            data-testid="rules-reset"
          >
            <RefreshIcon /> Reset
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={onValidate}
            disabled={busy}
            data-testid="rules-validate"
          >
            <CheckIcon /> {validate.isPending ? "Validating…" : "Validate"}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={onSave}
            disabled={busy || !dirty}
            data-testid="rules-save"
            title="Save (Ctrl/⌘+S)"
          >
            {save.isPending ? "Saving & recomputing…" : "Save"}
          </button>
        </div>
      </header>

      <div aria-live="polite">
        {feedback.kind === "valid" ? (
          <p
            role="status"
            className="flex items-center gap-2 rounded-lg border border-buff/40 bg-buff-deep/30 p-3 text-sm text-buff"
          >
            <CheckIcon /> {feedback.message}
          </p>
        ) : null}
        {feedback.kind === "saved" ? (
          <p
            role="status"
            className="flex items-center gap-2 rounded-lg border border-buff/40 bg-buff-deep/30 p-3 text-sm text-buff"
          >
            <CheckIcon /> Saved. Your character was recomputed with the new rules.
          </p>
        ) : null}
        {feedback.kind === "invalid" ? (
          <div
            role="alert"
            className="rounded-lg border border-debuff/50 bg-debuff-deep/30 p-3 text-sm"
            data-testid="rules-errors"
          >
            <p className="font-semibold text-debuff">{feedback.title}</p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5 font-mono text-xs text-ink-soft">
              {feedback.errors.map((e, i) => (
                <li key={`${i}-${e}`}>{e}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>

      <div className="h-[65vh] min-h-[24rem]">
        <RulesEditor
          value={text}
          onChange={setText}
          onSave={onSave}
          errors={errors}
          label="Rules YAML editor"
        />
      </div>
    </div>
  );
}
