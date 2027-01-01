import assert from "node:assert/strict";
import { test } from "node:test";

import { isCode, pieces, restoredPieces } from "./codes.ts";

const ANSWER = "[PATIENT-7K3Q9F] saw [DOCTOR-H2M8LT] on Monday. Call [ PHONE - 4QX7RB ].";

test("D-63 the codes of an answer are recognised, spaces inside them included", () => {
  const parts = pieces(ANSWER);
  assert.deepEqual(parts.filter((p) => p.family).map((p) => [p.text, p.family]),
    [["[PATIENT-7K3Q9F]", "name"], ["[DOCTOR-H2M8LT]", "name"], ["[ PHONE - 4QX7RB ]", "contact"]]);
  assert.equal(parts.map((p) => p.text).join(""), ANSWER);
});

test("D-63 the restored values are found again and the text stays the text", () => {
  const after = "Rosa Delgado saw Dr. Alan Ng on Monday. Call (217) 555-0143.";
  const parts = restoredPieces(pieces(ANSWER), after);
  assert.deepEqual(parts.filter((p) => p.family).map((p) => p.text), ["Rosa Delgado", "Dr. Alan Ng", "(217) 555-0143"]);
  assert.equal(parts.map((p) => p.text).join(""), after);
});

test("D-63 two codes side by side are one stretch, and a text that does not fit is shown plain", () => {
  const parts = restoredPieces(pieces("[PATIENT-7K3Q9F] [MRN-Z957CC]: stable"), "Rosa Delgado 4482913: stable");
  assert.deepEqual(parts.map((p) => p.text), ["Rosa Delgado 4482913", ": stable"]);
  assert.deepEqual(restoredPieces(pieces("a [PATIENT-7K3Q9F] b"), "something else"), [{ text: "something else" }]);
});

test("D-63 a code that stayed a code is told from a name", () => {
  assert.equal(isCode("[PATIENT-000000]"), true);
  assert.equal(isCode("[patient-7k3q9f]"), true);
  assert.equal(isCode("Rosa Delgado"), false);
  assert.equal(isCode(""), false);
});

test("F-21 a code an assistant wrote another way is shown as one, ordinary words are not", () => {
  const codes = (text: string) => pieces(text).filter((p) => p.family).map((p) => [p.text, p.family]);
  for (const code of ["\\[PATIENT-7K3Q9F\\]", "[PATIENT\u20117K3Q9F]", "[**PATIENT-7K3Q9F**]", "PATIENT-7K3Q9F", "[PATIENT\\-7K3Q9F]"]) {
    assert.deepEqual(codes(`Plan for ${code}, stable.`), [[code, "name"]], code);
    assert.equal(isCode(code), true);
  }
  assert.deepEqual(codes("[HEALTH\\_PLAN-7K3Q9F] and **[MRN-Z957CC]**").map((c) => c[1]), ["id", "id"]);
  assert.deepEqual(codes("PATIENT-CENTERED, patient-focused, PATIENT-DRIVEN, ID-123456, [PATIENT-7K3Q9F or PATIENT-7K3Q9F]"), []);
});
