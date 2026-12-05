import { useId, useState, type FormEvent } from "react";
import { ApiError, errorMessage } from "../api/client";
import { useCreateManualEntry, useMetricKinds } from "../api/hooks";
import { formatMetric, humanizeKind } from "../lib/format";
import {
  CUSTOM_OPTION,
  NOTE_MAX,
  validateManualEntry,
  type ManualEntryErrors,
  type ManualEntryForm as FormState,
} from "../lib/validation";
import { CheckIcon } from "./Icons";

const EMPTY: FormState = { kind: "", customName: "", value: "", unit: "", ts: "", endTs: "", note: "" };

export function ManualEntryForm() {
  const id = useId();
  const kinds = useMetricKinds();
  const create = useCreateManualEntry();
  const [form, setForm] = useState<FormState>(EMPTY);
  const [errors, setErrors] = useState<ManualEntryErrors>({});
  const [serverErrors, setServerErrors] = useState<string[]>([]);
  const [success, setSuccess] = useState<string | null>(null);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setErrors((e) => ({ ...e, [key]: undefined }));
    setSuccess(null);
  };

  const selected = kinds.data?.find((k) => k.id === form.kind);
  const isCustom = form.kind === CUSTOM_OPTION;

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    setServerErrors([]);
    const result = validateManualEntry(form, kinds.data ?? []);
    setErrors(result.errors);
    if (!result.payload) return;
    const payload = result.payload;
    create.mutate(payload, {
      onSuccess: (ev) => {
        setSuccess(`Logged ${formatMetric(ev.value, ev.unit)} of ${humanizeKind(ev.kind)}.`);
        setForm((f) => ({ ...EMPTY, kind: f.kind, customName: f.customName, unit: isCustom ? f.unit : "" }));
      },
      onError: (err) => {
        setServerErrors(
          err instanceof ApiError
            ? [err.detail, ...err.errors.filter((e) => e !== err.detail)]
            : [errorMessage(err)],
        );
      },
    });
  };

  const fieldId = (name: string) => `${id}-${name}`;
  const errorId = (name: keyof FormState) => (errors[name] ? `${fieldId(name)}-error` : undefined);
  const describe = (name: keyof FormState) => ({
    "aria-invalid": errors[name] ? true : undefined,
    "aria-describedby": errorId(name),
  });
  const fieldError = (name: keyof FormState) =>
    errors[name] ? (
      <p id={errorId(name)} className="field-error">
        {errors[name]}
      </p>
    ) : null;

  return (
    <form
      data-testid="manual-entry-form"
      onSubmit={onSubmit}
      noValidate
      className="space-y-3"
      aria-label="Manual entry"
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <label className="field-label" htmlFor={fieldId("kind")}>
            What
          </label>
          <select
            id={fieldId("kind")}
            name="kind"
            className="field-input"
            value={form.kind}
            onChange={(e) => set("kind", e.target.value)}
            disabled={kinds.isPending}
            {...describe("kind")}
          >
            <option value="">{kinds.isPending ? "Loading kinds…" : "Choose a metric…"}</option>
            {(kinds.data ?? []).map((k) => (
              <option key={k.id} value={k.id}>
                {humanizeKind(k.id)} ({k.unit})
              </option>
            ))}
            <option value={CUSTOM_OPTION}>Custom metric…</option>
          </select>
          {fieldError("kind")}
          {selected ? <p className="mt-1 text-xs text-muted">{selected.description}</p> : null}
          {kinds.isError ? (
            <p className="field-error">Could not load metric kinds: {errorMessage(kinds.error)}</p>
          ) : null}
        </div>
        {isCustom ? (
          <div>
            <label className="field-label" htmlFor={fieldId("customName")}>
              Custom name
            </label>
            <div className="flex items-center">
              <span className="rounded-l-lg border border-r-0 border-rim bg-surface-2 px-2 py-2 font-mono text-sm text-muted">
                custom.
              </span>
              <input
                id={fieldId("customName")}
                name="customName"
                className="field-input rounded-l-none"
                placeholder="pushups"
                value={form.customName}
                onChange={(e) => set("customName", e.target.value)}
                autoComplete="off"
                {...describe("customName")}
              />
            </div>
            {fieldError("customName")}
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <label className="field-label" htmlFor={fieldId("value")}>
            Value
          </label>
          <input
            id={fieldId("value")}
            name="value"
            className="field-input"
            inputMode="decimal"
            placeholder={selected?.id === "mood" ? "1–5" : "e.g. 30"}
            value={form.value}
            onChange={(e) => set("value", e.target.value)}
            autoComplete="off"
            {...describe("value")}
          />
          {fieldError("value")}
        </div>
        <div>
          <label className="field-label" htmlFor={fieldId("unit")}>
            Unit
          </label>
          <input
            id={fieldId("unit")}
            name="unit"
            className="field-input read-only:text-muted"
            value={isCustom ? form.unit : (selected?.unit ?? "")}
            readOnly={!isCustom}
            placeholder={isCustom ? "e.g. count" : "set by the metric"}
            onChange={(e) => set("unit", e.target.value)}
            autoComplete="off"
            {...describe("unit")}
          />
          {fieldError("unit")}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <label className="field-label" htmlFor={fieldId("ts")}>
            When <span className="font-normal normal-case text-muted">(empty = now)</span>
          </label>
          <input
            id={fieldId("ts")}
            name="ts"
            type="datetime-local"
            className="field-input"
            value={form.ts}
            onChange={(e) => set("ts", e.target.value)}
            {...describe("ts")}
          />
          {fieldError("ts")}
        </div>
        <div>
          <label className="field-label" htmlFor={fieldId("endTs")}>
            Until <span className="font-normal normal-case text-muted">(optional)</span>
          </label>
          <input
            id={fieldId("endTs")}
            name="endTs"
            type="datetime-local"
            className="field-input"
            value={form.endTs}
            onChange={(e) => set("endTs", e.target.value)}
            {...describe("endTs")}
          />
          {fieldError("endTs")}
        </div>
      </div>

      <div>
        <label className="field-label" htmlFor={fieldId("note")}>
          Note <span className="font-normal normal-case text-muted">(optional)</span>
        </label>
        <textarea
          id={fieldId("note")}
          name="note"
          className="field-input min-h-16"
          maxLength={NOTE_MAX + 50}
          value={form.note}
          onChange={(e) => set("note", e.target.value)}
          {...describe("note")}
        />
        <div className="flex justify-between">
          {fieldError("note")}
          <span className={`ml-auto text-xs ${form.note.length > NOTE_MAX ? "text-debuff" : "text-muted"}`}>
            {form.note.length}/{NOTE_MAX}
          </span>
        </div>
      </div>

      {serverErrors.length > 0 ? (
        <div
          role="alert"
          className="rounded-lg border border-debuff/50 bg-debuff-deep/30 p-3 text-sm text-debuff"
        >
          <ul className="list-disc pl-5">
            {serverErrors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {success ? (
        <p role="status" className="flex items-center gap-2 text-sm text-buff">
          <CheckIcon /> {success}
        </p>
      ) : null}

      <button
        type="submit"
        className="btn btn-primary w-full sm:w-auto"
        data-testid="manual-entry-submit"
        disabled={create.isPending}
      >
        {create.isPending ? "Logging…" : "Log entry"}
      </button>
    </form>
  );
}
