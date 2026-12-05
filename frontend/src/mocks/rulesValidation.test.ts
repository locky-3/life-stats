import { describe, expect, it } from "vitest";
import { MOCK_RULES_TEXT } from "./rulesText";
import { validateRulesText } from "./rulesValidation";

describe("mock rules validation", () => {
  it("accepts the shipped rules and equivalent YAML spellings", () => {
    expect(validateRulesText(MOCK_RULES_TEXT)).toEqual({ valid: true, errors: [] });
    for (const v of ['"version": 1', "'version': 1", "version: !!int 1", "? version\n: 1"])
      expect(validateRulesText(MOCK_RULES_TEXT.replace(/^version: 1$/m, v)).valid).toBe(true);
    expect(validateRulesText("{version: 1, stats: []}").valid).toBe(true);
  });

  it("requires schema version 1", () => {
    expect(validateRulesText("stats: []\n").errors).toContain("version: required (use `version: 1`)");
    expect(validateRulesText("version: 2\n").errors).toContain("version: unsupported schema version 2");
    expect(validateRulesText('version: "1"\n').valid).toBe(false);
  });

  it("reports YAML syntax errors, unknown keys and bad numbers with line numbers", () => {
    expect(validateRulesText("version: 1\nstats:\n\t- id: STR\n").errors[0]).toMatch(/^line 3: /);
    expect(validateRulesText("version: 1\nversion: 1\n").errors[0]).toMatch(/^line 2: /);
    expect(validateRulesText("version: 1\nextra: 3\n").errors).toEqual([
      "line 2: extra: unknown top-level key",
    ]);
    expect(
      validateRulesText("version: 1\nquests:\n  - {id: q, target: 0}\nbuffs:\n  - multiplier: -1\n").errors,
    ).toEqual(["line 3: target must be > 0", "line 5: multiplier must be > 0"]);
    expect(validateRulesText("- just\n- a list\n").errors).toEqual([
      "The rules file must be a mapping of top-level keys.",
    ]);
  });
});
