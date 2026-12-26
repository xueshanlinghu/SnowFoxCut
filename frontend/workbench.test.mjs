import { settingsStrings } from "./src/settingsStrings.ts";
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
    ...Object.keys(settingsStrings),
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
    ...Object.values(settingsStrings),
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

import { playlist } from "./src/audition.ts";
import { insertEdits } from "./src/editing.ts";
import { speechIndex } from "./src/listening.ts";

test("Audition uses edited spans, preserves kept speech and jumps to the next marker", () => {
  const cuts = [
    { start: 10, end: 20, enabled: true, listen: true },
    { start: 41, end: 47, enabled: true },
    { start: 61, end: 70, enabled: false, listen: true, locked: true },
  ];
  const seq = compose(cuts, 100);
  const queue = playlist(seq, cuts, 10, 1);
  assert.equal(queue.total, 40);
  assert.deepEqual(queue.spans, [
    [0, 10],
    [20, 30],
    [51, 71],
  ]);
  assert.deepEqual(queue.at(10), { index: 0, slot: 0, frame: 10, raw: 20 });
  assert.deepEqual(queue.at(20), { index: 2, slot: 1, frame: 35, raw: 51 });
  assert.equal(queue.at(30).raw, 61);
  assert.equal(queue.at(40), null);
});
test("Playlist truncates correctly at edges and handles no flags", () => {
  const cuts = [
    { start: 0, end: 5, enabled: true, listen: true },
    { start: 95, end: 100, enabled: true, listen: true },
  ];
  const seq = compose(cuts, 100);
  assert.deepEqual(playlist(seq, cuts, 10, 1.5).spans, [
    [5, 20],
    [80, 95],
  ]);
  assert.equal(playlist(seq, [], 10, 3).at(0), null);
});
test("Protect restored speech and support unlocking legacy manual decisions", () => {
  const edit = { start: 12, end: 16, enabled: true };
  const original = { start: 10, end: 20, enabled: false, locked: true };
  assert.throws(() => insertEdits([original], [edit]), /protectConflict/);
  assert.equal(
    compose([{ ...original, editId: "old", locked: false }], 30).markers[0]
      .locked,
    false,
  );
  assert.equal(
    compose([{ start: 1, end: 5, enabled: true, editId: "old" }], 30).markers[0]
      .locked,
    true,
  );
});
test("Priority threshold follows preset and still excludes silent waits", () => {
  const rows = [{ text: "口播", start: 0, end: 5 }];
  const cut = { start: 0, end: 150, enabled: true };
  const wave = Array(500).fill(-20);
  assert.equal(speechIndex(rows, wave, 30, 4)(cut), true);
  assert.equal(speechIndex(rows, wave, 30, 6)(cut), false);
  assert.equal(speechIndex(rows, Array(500).fill(-60), 30, 4)(cut), false);
});

import { recentProjects } from "./src/recentProjects.ts";

test("Both recent lists include the current project and at most eleven others", () => {
  const history = Array.from({ length: 25 }, (_, n) => ({
    id: String(n),
    name: "Recording " + n,
    path: "/projects/" + n + ".tscproj",
  }));
  const recent = recentProjects(history, "22");
  assert.equal(recent.length, 12);
  assert.deepEqual(recent, [history[22], ...history.slice(0, 11)]);
  assert.deepEqual(recentProjects(history, ""), history.slice(0, 12));
  assert.deepEqual(recentProjects([], ""), []);
  assert.deepEqual(recentProjects(history, "22", " RECORDING 22 "), [
    history[22],
  ]);
  assert.deepEqual(recentProjects(history, "22", "14.TSCPROJ"), [history[14]]);
  assert.equal(recentProjects(history, "", "recording").length, 12);
  assert.equal(history.length, 25);
  assert.equal(history[0].id, "0");
});

test("A linked project occupies one recent slot and distinct copies remain accessible", () => {
  const latest = { id: "first", name: "Demo", path: "/a/demo.tscproj" };
  const older = { ...latest, id: "older", name: "Demo V2" };
  const other = { ...latest, id: "second", path: "/b/demo.tscproj" };
  const copies = [
    { id: "a", name: "Demo" },
    { id: "b", name: "Demo" },
  ];
  const history = [latest, older, other, ...copies];
  assert.deepEqual(recentProjects(history, ""), [latest, other, ...copies]);
  assert.deepEqual(recentProjects(history, "older"), [older, other, ...copies]);
  assert.deepEqual(recentProjects(history, "", "V2"), [older]);
});
