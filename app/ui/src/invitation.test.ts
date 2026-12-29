import assert from "node:assert/strict";
import { test } from "node:test";

import { addressLine, readInvitation, writeInvitation } from "./invitation.ts";

const OMAR = { address: "clinic-pc, 192.168.1.20", checkCode: "7K3Q-9FAB-CDEF-0123", login: "omar.diaz", startCode: "QQQQ-WWWW-1111-2222" };
const EN = { title: "ClinicSafeAI: Omar Diaz, Hill Street Clinic", address: "Server address", check: "Check code", login: "Login", start: "First sign-in code" };
const ZH = { title: "ClinicSafeAI：Omar Diaz，Hill Street Clinic", address: "服务器地址", check: "校验码", login: "登录名", start: "首次登录代码" };

test("D-65: an invitation is read back as it was written, in both languages", () => {
  for (const words of [EN, ZH]) {
    assert.deepEqual(readInvitation(writeInvitation(OMAR, words)), OMAR);
    assert.deepEqual(readInvitation(`Hi Omar, here it is: try it.\n\n${writeInvitation(OMAR, words)}\n\nSarah`), OMAR);
  }
});

test("D-65: a mail program that joins the lines, and full-width colons, do not matter", () => {
  assert.deepEqual(readInvitation(writeInvitation(OMAR, EN).replaceAll("\n", " ")), OMAR);
  assert.deepEqual(readInvitation(writeInvitation(OMAR, ZH).replaceAll(": ", "：").replaceAll("\n", "\r\n")), OMAR);
});

test("D-65: one address, another port, and codes in small letters", () => {
  const plain = { ...OMAR, address: "clinic-pc:9443" };
  assert.deepEqual(readInvitation(writeInvitation(plain, EN).toLowerCase()), plain);
});

test("D-65: any other text is no invitation", () => {
  for (const text of ["", "clinic-pc", "Check code: 7K3Q-9FAB-CDEF-0123", writeInvitation(OMAR, EN).slice(0, -3), "a: b c: d e: f"]) {
    assert.equal(readInvitation(text), null, text);
  }
});

test("D-65: a long text without one is given up on at once", () => {
  const began = Date.now();
  readInvitation("a: b, ".repeat(20_000));
  readInvitation(":".repeat(20_000));
  assert.ok(Date.now() - began < 2000, `${Date.now() - began} ms`);
});

test("D-65: the server's name and its first number are what others try", () => {
  assert.equal(addressLine(["clinic-pc", "clinic-pc.local", "192.168.1.20", "172.17.0.1"], 8443), "clinic-pc, 192.168.1.20");
  assert.equal(addressLine(["192.168.1.20"], 9443), "192.168.1.20:9443");
});
