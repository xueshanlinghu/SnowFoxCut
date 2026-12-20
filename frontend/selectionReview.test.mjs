import { test } from "node:test";
import assert from "node:assert/strict";
import { compose } from "./src/model.ts";
import { resizeDraft, draftPreview } from "./src/selectionReview.ts";
import { insertEdits, removeEdit } from "./src/editing.ts";
const cuts = [
  { start: 12, end: 22, enabled: true },
  { start: 30, end: 34, enabled: false, locked: true },
  { start: 50, end: 60, enabled: true, kind: "停顿" },
];
const seq = compose(cuts, 120, [95]);
const draft = {
  bounds: { start: 25, end: 102 },
  index: 0,
  items: [
    { start: 39, end: 50, enabled: true, kind: "重录" },
    { start: 67, end: 72, enabled: false },
    { start: 79, end: 84, enabled: true },
  ],
};
test("Draft edges stay in selection and respect locks, seams, neighbouring candidates and minimum duration", () => {
  const move = (index, side, f) =>
    resizeDraft({ ...draft, index }, cuts, seq, side, f).items[index][side];
  assert.equal(move(0, "start", 0), 34);
  assert.equal(move(0, "end", 70), 50);
  assert.equal(move(1, "start", 50), 60);
  assert.equal(move(1, "end", 97), 79);
  assert.equal(move(2, "end", 115), 95);
  assert.equal(move(2, "start", 87), 83);
  assert.equal(move(0, "end", 1), 40);
  assert.equal(draft.items[0].start, 39);
});
test("Auditions keep earlier cuts and apply only checked ranges for continuous preview", () => {
  const listen = (k) => draftPreview(draft, cuts, 120, seq, 6, k);
  assert.equal(listen("before").timeline.total, 100);
  assert.equal(listen("only").end - listen("only").start, 11);
  assert.equal(listen("after").timeline.total, 89);
  assert.equal(listen("all").timeline.total, 84);
  assert.equal(listen("all").timeline.source(29), 60);
  assert.equal(listen("all").returnFrame, 29);
  assert.equal(cuts.length, 3);
});
test("Applied draft cut restores the covered pause independently", () => {
  const items = draft.items
    .filter((c) => c.enabled)
    .map((c, i) => ({ ...c, editId: "d" + i, locked: true }));
  const result = insertEdits(cuts, items);
  assert.equal(compose(result, 120).total, 84);
  const one = removeEdit(result, "d0");
  assert.equal(compose(one, 120).total, 95);
  assert.deepEqual(removeEdit(one, "d1"), cuts);
});
