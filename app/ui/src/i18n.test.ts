import assert from "node:assert/strict";
import { test } from "node:test";

import { missingKeys, translator } from "./i18n.ts";

test("every English text has a Simplified Chinese text", () => {
  assert.deepEqual(missingKeys("zh-CN"), []);
});

test("placeholders are filled in both languages", () => {
  assert.equal(translator("en")("lab.running", { done: 3, total: 8 }), "Checking note 3 of 8…");
  assert.equal(translator("zh-CN")("history.retention", { n: 30 }), "任务保留 30 天，可在设置中更改。");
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
