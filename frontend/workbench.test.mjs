import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { labels } from "./src/menuStrings.ts";
import { editorStrings, summaries } from "./src/editorStrings.ts";
import { platformOf } from "./src/platform.ts";
import { compose } from "./src/model.ts";

test("Keyboard and file menu wording select the host platform", () => {
  for (const [os, id] of [
    ["MacIntel", "mac"],
    ["macOS", "mac"],
    ["Win32", "win"],
    ["Windows", "win"],
    ["Linux x86_64", "linux"],
    ["", "other"],
  ]) {
    assert.equal(platformOf(os), id);
    for (const prefix of ["finder", "showFile"])
      assert.ok(labels[prefix + "_" + id].every(Boolean));
  }
  assert.equal(platformOf("MacIntel", true), "other");
});
test("Editor labels have English text, preserving interpolation variables", () => {
  const keys = new Set([
    ...Object.keys(editorStrings),
    ...Object.keys(summaries),
    ...Object.values(labels).map((v) => v[0]),
  ]);
  for (const file of readdirSync("src").filter((s) => s.endsWith(".tsx"))) {
    const text = readFileSync("src/" + file, "utf8");
    for (const [, key] of text.matchAll(/\b(?:tr|t)\(\s*["']([^"']+)["']/g)) {
      if (/[\u4e00-\u9fff]/.test(key))
        assert.ok(keys.has(key), file + " " + key);
    }
  }
  for (const [zh, en] of [
    ...Object.entries(editorStrings),
    ...Object.values(summaries),
    ...Object.values(labels),
  ]) {
    assert.ok(zh && en);
    assert.deepEqual(
      zh.match(/{{\w+}}/g)?.sort(),
      en.match(/{{\w+}}/g)?.sort(),
    );
  }
});
test("Cuts inside a pre-trimmed timeline retain original joins and skip removed joins", () => {
  const seq = compose(
    [
      { start: 8, end: 12, enabled: true },
      { start: 31, end: 33, enabled: false },
    ],
    40,
    [10, 20, 30],
  );
  assert.deepEqual(
    seq.seams.map((m) => m.point),
    [16, 26],
  );
  assert.deepEqual(
    seq.joints.map((m) => m.point),
    [8, 16, 26],
  );
  assert.equal(seq.total, 36);
  assert.equal(seq.source(8), 12);
});

test("The application and npm metadata use the shared three-part version", () => {
  const version = readFileSync("../VERSION", "utf8").trim();
  assert.match(version, /^(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}$/);
  const pkg = JSON.parse(readFileSync("package.json", "utf8"));
  const lock = JSON.parse(readFileSync("package-lock.json", "utf8"));
  for (const item of [pkg, lock, lock.packages[""]])
    assert.equal(item.version, version);
});
