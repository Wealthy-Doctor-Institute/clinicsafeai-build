import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

import { KEYS, missingKeys, translator } from "./i18n.ts";
import { daysKept } from "./labels.ts";

const source = (folder: string): string => readdirSync(folder, { withFileTypes: true }).map((e) => {
  const path = join(folder, e.name);
  if (e.isDirectory()) return source(path);
  return /\.tsx?$/.test(e.name) && !/\.test\.ts$|^i18n\.ts$/.test(e.name) ? readFileSync(path, "utf-8") : "";
}).join("\n");

test("every English text has a Simplified Chinese text", () => {
  assert.deepEqual(missingKeys("zh-CN"), []);
});

test("every text is used on a screen", () => {
  const code = source(import.meta.dirname);
  // The names of states, file types and roles are put together from what the engine answers.
  assert.deepEqual(KEYS.filter((k) => !code.includes(`"${k}"`) && !/^(state|source|role)\./.test(k)), []);
});

test("placeholders are filled in both languages", () => {
  assert.equal(translator("en")("lab.running", { done: 3, total: 8 }), "Checking note 3 of 8…");
  assert.equal(translator("zh-CN")("history.cleared", { n: 30 }), "历史记录已清空（30 个任务）。");
});

test("one day is written as one day, not '1 days' (SET-017)", () => {
  assert.equal(translator("en")("set.day"), "day");
  assert.equal(translator("en")("set.days"), "days");
  assert.equal(daysKept(1), "Records are now kept for 1 day.");
  assert.equal(daysKept(365), "Records are now kept for 365 days.");
});

test("no compliance claims in either language (CLAUDE.md invariant 8)", () => {
  for (const language of ["en", "zh-CN"] as const) {
    const t = translator(language);
    for (const key of KEYS) assert.ok(!/HIPAA compliant|de-identified|符合 HIPAA|已去标识/i.test(t(key)), `${language} ${key}`);
  }
});
