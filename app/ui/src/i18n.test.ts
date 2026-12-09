import assert from "node:assert/strict";
import { test } from "node:test";

import { missingKeys, translator } from "./i18n.ts";
import { daysKept } from "./labels.ts";

test("every English text has a Simplified Chinese text", () => {
  assert.deepEqual(missingKeys("zh-CN"), []);
});

test("placeholders are filled in both languages", () => {
  assert.equal(translator("en")("lab.running", { done: 3, total: 8 }), "Checking note 3 of 8…");
  assert.equal(translator("zh-CN")("history.retention", { n: 30 }), "任务保留 30 天，可在设置中更改。");
});

test("one day is written as one day, not '1 days' (SET-017)", () => {
  assert.equal(translator("en")("history.retention.one"), "Tasks are kept for 1 day. Change this in Settings.");
  assert.equal(translator("zh-CN")("history.retention.one"), "任务保留 1 天，可在设置中更改。");
  assert.equal(daysKept(1), "Records are now kept for 1 day.");
  assert.equal(daysKept(365), "Records are now kept for 365 days.");
});

test("no compliance claims in either language (CLAUDE.md invariant 8)", () => {
  for (const language of ["en", "zh-CN"] as const) {
    const t = translator(language);
    for (const key of ["new.lede", "new.step3.body", "lab.note", "history.lede"] as const) {
      const text = t(key);
      assert.ok(!/HIPAA compliant|de-identified|符合 HIPAA|已去标识/i.test(text), `${language} ${key}`);
    }
  }
});
