import { test } from "node:test";
import assert from "node:assert/strict";
import { compose, signature, time } from "./src/model.ts";
const cuts = [
  { start: 10, end: 20, enabled: true },
  { start: 40, end: 45, enabled: false },
  { start: 50, end: 70, enabled: true },
];
test("Ripple deletes produce an uninterrupted output. Joints belong to the next clip.", () => {
  const s = compose(cuts, 100);
  assert.equal(s.total, 70);
  assert.deepEqual(s.points, [10, 30, 40]);
  assert.deepEqual(
    [0, 9, 10, 39, 40, 69].map(s.source),
    [0, 9, 20, 49, 70, 99],
  );
  for (let i = 0; i < s.total; i++) assert.equal(s.output(s.source(i)), i);
  for (let f = 50; f < 70; f++) assert.equal(s.output(f), 40);
});
test("Restoring a cut returns its frames without moving the other source boundaries", () => {
  const updated = cuts.map((c, i) => (i === 0 ? { ...c, enabled: false } : c));
  const s = compose(updated, 100);
  assert.notEqual(signature(cuts), signature(updated));
  assert.equal(s.total, 80);
  assert.deepEqual(s.points, [10, 40, 50]);
  assert.equal(s.source(50), 70);
  assert.equal(compose([], 100).source(99), 99);
});
test("Frame clock rolls over at exactly 30 frames", () => {
  assert.equal(time(1799, 30), "00:59:29");
  assert.equal(time(1800, 30), "01:00:00");
});
test("Trimming both ends creates no phantom clips and maps to original frame numbers", () => {
  const s = compose(
    [
      { start: 0, end: 10, enabled: true },
      ...cuts.slice(1),
      { start: 95, end: 100, enabled: true },
    ],
    100,
  );
  assert.deepEqual(
    s.clips.map((c) => [c.from, c.to]),
    [
      [10, 50],
      [70, 95],
    ],
  );
  assert.equal(s.total, 65);
  assert.equal(s.source(0), 10);
  assert.equal(s.source(64), 94);
  assert.equal(s.output(0), 0);
  assert.equal(s.output(96), 65);
  for (let i = 0; i < s.total; i++) assert.equal(s.output(s.source(i)), i);
});
test("A review marker can be retained without splitting footage, seams are physical joins", () => {
  const plan = [
    { start: 0, end: 8, enabled: true },
    { start: 25, end: 35, enabled: false, review: true },
    { start: 60, end: 75, enabled: false },
    { start: 95, end: 100, enabled: true },
  ];
  const s = compose(plan, 100, [70]);
  assert.equal(s.markers.length, 4);
  assert.deepEqual(
    s.markers.map((m) => m.state),
    ["首尾裁剪", "待复核", "已保留", "首尾裁剪"],
  );
  assert.equal(s.seams.length, 1);
  assert.equal(s.joints.length, 1);
  assert.equal(s.clips.length, 2);
  assert.equal(s.source(s.seams[0].point), 70);
  const cut = compose(
    plan.map((c, i) => (i === 2 ? { ...c, enabled: true } : c)),
    100,
    [70],
  );
  assert.equal(cut.seams.length, 0);
  assert.equal(cut.joints.length, 1);
  assert.equal(cut.joints[0].index, 2);
  assert.equal(cut.source(cut.joints[0].point), 75);
});
test("7 original candidates give two internal cuts, two trims, three pending and a recording seam", () => {
  const c = [
    [0, 8],
    [150, 168],
    [2215, 2473],
    [6394, 6422],
    [10869, 10881],
    [16067, 16075],
    [17086, 17092],
  ].map(([start, end], i) => ({
    start,
    end,
    enabled: [0, 1, 4, 6].includes(i),
    review: [2, 3, 5].includes(i),
  }));
  const seq = compose(c, 17092, [16073]);
  assert.equal(seq.markers.length, 7);
  assert.equal(seq.edges, 2);
  assert.equal(seq.joints.length, 3);
  assert.equal(seq.clips.length, 4);
  assert.equal(seq.markers.filter((m) => m.state === "待复核").length, 3);
});

import { frameAt, scrollGeometry, zoomLeft } from "./src/viewport.ts";
test("Scrollbar travels exactly from head to tail at every zoom including the minimum thumb size", () => {
  for (const zoom of [1, 1.1, 2, 8, 256]) {
    const viewport = 989,
      width = viewport * zoom;
    const geometry = scrollGeometry(viewport, width, 0);
    assert.ok(geometry.thumb >= 38);
    assert.equal(geometry.position(-500), 0);
    assert.equal(
      geometry.position(viewport - geometry.thumb),
      width - viewport,
    );
    assert.equal(geometry.position(viewport + 500), width - viewport);
    const middle = scrollGeometry(viewport, width, (width - viewport) / 2);
    assert.ok(
      Math.abs(middle.position(middle.offset) - (width - viewport) / 2) < 1e-6,
    );
  }
});
test("Scrub outside the visible range stays at its edge, including the last frame", () => {
  assert.equal(frameAt(-50, 1000, 1000, 4000, 8000), 2000);
  assert.equal(frameAt(1250, 1000, 1000, 4000, 8000), 4000);
  assert.equal(frameAt(1000, 3000, 1000, 4000, 8000), 7999);
  assert.equal(frameAt(500, 3000, 1000, 4000, 8000), 7000);
});
test("Zoom anchors the playhead if visible and the section being browsed otherwise", () => {
  assert.equal(zoomLeft(500, 1000, 2000, 4000, 800), 1300);
  assert.equal(zoomLeft(500, 1000, 2000, 4000, 120), 1500);
  assert.equal(zoomLeft(500, 1000, 2000, 1000, 800), 0);
});

import {
  insertEdits,
  removeEdit,
  originalRange,
  upcoming,
  nextRate,
  matches,
} from "./src/editing.ts";
test("J and L start at 1x, change direction and stop accelerating at 4x", () => {
  let r = 0;
  for (const dir of [-1, 1, -1])
    for (const speed of [1, 1.5, 2, 3, 4, 4]) {
      r = nextRate(r, dir);
      assert.equal(r, dir * speed);
    }
});
test("Review follows the next visible marker, including the exact frame", () => {
  const points = [10, 20, 30, 40];
  for (const [f, i] of [
    [0, 1],
    [20, 1],
    [21, 3],
    [70, 3],
  ])
    assert.equal(upcoming(points, [1, 3], f), i);
  assert.equal(upcoming(points, [], 1), -1);
  assert.equal(matches({ kind: "旁人说话" }, "重录"), true);
  assert.equal(matches({ kind: "停顿", listen: true }, "建议试听"), true);
});
test("Selections never consume hidden frames at either endpoint", () => {
  const s = compose(cuts, 100);
  assert.deepEqual(originalRange(s, { start: 10, end: 40 }), {
    start: 20,
    end: 50,
  });
  assert.deepEqual(originalRange(s, { start: 9, end: 10 }), {
    start: 9,
    end: 10,
  });
  assert.throws(() => originalRange(s, { start: 0, end: 70 }));
});
test("Undo across an existing join restores its exact decision and other edits", () => {
  const s = compose(cuts, 100);
  const edit = {
    ...originalRange(s, { start: 8, end: 13 }),
    enabled: true,
    editId: "a",
  };
  const another = { start: 81, end: 85, enabled: true, editId: "b" };
  const next = insertEdits(cuts, [edit, another]);
  assert.equal(compose(next, 100).total, 61);
  assert.deepEqual(removeEdit(removeEdit(next, "a"), "b"), cuts);
});

import {
  playbackSpans,
  setPlaybackSpeed,
  spliceAudio,
} from "./src/playback.ts";

function toneWav() {
  // One 16-bit sample per frame. Include a padded metadata chunk as in FFmpeg WAVs.
  const header = Buffer.alloc(54);
  header.write("RIFF");
  header.writeUInt32LE(246, 4);
  header.write("WAVEfmt ", 8);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);
  header.writeUInt16LE(1, 22);
  header.writeUInt32LE(30, 24);
  header.writeUInt32LE(60, 28);
  header.writeUInt16LE(2, 32);
  header.writeUInt16LE(16, 34);
  header.write("JUNK", 36);
  header.writeUInt32LE(1, 40);
  header.write("data", 46);
  header.writeUInt32LE(200, 50);
  const wav = new Uint8Array(254);
  wav.set(header);
  new Int16Array(wav.buffer, 54).set(Array.from({ length: 100 }, (_, i) => i));
  return wav.buffer;
}
async function playSamples(s, first, last) {
  const wav = spliceAudio(toneWav(), 30, playbackSpans(s, first, last));
  const out = await wav.arrayBuffer();
  assert.equal(wav.type, "audio/wav");
  assert.equal(new DataView(out).getUint32(4, true), out.byteLength - 8);
  assert.equal(new DataView(out).getUint32(50, true), out.byteLength - 54);
  return new Int16Array(out, 54);
}
test("Each forward playback speed enables pitch correction on the audible player", () => {
  for (const speed of [1, 1.5, 2, 3, 4]) {
    const media = { preservesPitch: false, playbackRate: 0 };
    setPlaybackSpeed(media, speed);
    assert.equal(media.preservesPitch, true);
    assert.equal(media.playbackRate, speed);
  }
});
test("Audio starts at the playhead and appends all remaining clips in video order", async () => {
  const s = compose(cuts, 100, [25, 78]);
  for (let first = 0; first < s.total; first++) {
    const audio = await playSamples(s, first, s.total);
    assert.deepEqual(
      [...audio],
      Array.from({ length: s.total - first }, (_, i) => s.source(first + i)),
    );
  }
});

test("An audition across adjacent manual and automatic cuts skips both without overwriting the lead-in", async () => {
  const s = compose(
    [cuts[0], { start: 20, end: 26, enabled: true, editId: "extra" }],
    100,
  );
  assert.deepEqual(
    [...(await playSamples(s, 7, 14))],
    [7, 8, 9, 26, 27, 28, 29],
  );
  assert.deepEqual([...(await playSamples(s, 10, 13))], [26, 27, 28]);
  assert.deepEqual([...(await playSamples(s, 0, 3))], [0, 1, 2]);
  assert.deepEqual(
    [...(await playSamples(s, s.total - 3, s.total))],
    [97, 98, 99],
  );
});

test("Manual markers retain their identity next to an automatic cut at the same frame", () => {
  const plan = [
    { start: 10, end: 20, enabled: true, kind: "停顿" },
    {
      start: 20,
      end: 26,
      enabled: true,
      kind: "手动剪切",
      origin: "手动",
      editId: "manual",
    },
    {
      start: 40,
      end: 45,
      enabled: true,
      kind: "吞咽口水",
      origin: "选区 AI",
      editId: "ai",
    },
    { start: 70, end: 75, enabled: true, kind: "停顿", listen: true },
  ];
  const seq = compose(plan, 100);
  assert.equal(seq.points[0], seq.points[1]);
  assert.deepEqual(
    seq.markers.map((m) => m.manual),
    [false, true, false, false],
  );
  assert.equal(seq.markers[3].listen, true);
  const restored = compose([{ ...plan[1], enabled: false }], 100).markers[0];
  assert.equal(restored.manual, true);
  assert.equal(restored.state, "已保留");
});

import { speechIndex, listeningCues } from "./src/listening.ts";
test("Only sustained transcribed speech gets priority, excluding quiet waits even if ASR spans them", () => {
  const rows = [
    { start: 0, end: 25, text: "先讲解这一段" },
    { start: 5, end: 17, text: "重复窗口" },
  ];
  const wave = Array(2500).fill(-70);
  const cut = { start: 0, end: 750, enabled: true, review: false };
  assert.equal(speechIndex(rows, wave, 30)(cut), false);
  wave.fill(-20, 500, 1200);
  assert.equal(speechIndex(rows, wave, 30)(cut), false);
  wave.fill(-20, 1600, 1700);
  const isLong = speechIndex(rows, wave, 30);
  assert.ok(isLong(cut));
  assert.equal(isLong({ ...cut, start: 151 }), false);
  assert.equal(isLong({ ...cut, enabled: false }), false);
  assert.equal(isLong({ ...cut, review: true }), false);
  assert.equal(speechIndex([], wave, 30)(cut), false);
  assert.equal(
    speechIndex([{ start: 0, end: 25, text: "……" }], wave, 30)(cut),
    false,
  );
});
test("Presentation flags follow edits and preserve manual colors, ordinary listen flags and the underlying plan", () => {
  const all = [
    { start: 0, end: 600, enabled: true, kind: "手动剪切", origin: "手动" },
    { start: 600, end: 1200, enabled: true, kind: "停顿", listen: true },
  ];
  const isLong = speechIndex(
    [{ start: 0, end: 20, text: "完整的第一段口播内容" }],
    Array(4000).fill(-20),
    30,
  );
  const cues = listeningCues(all, isLong);
  assert.equal(cues.filter((c) => matches(c, "建议试听")).length, 2);
  assert.equal(cues.filter((c) => c.longSpeech).length, 1);
  const seq = compose(cues, 1250);
  assert.equal(seq.markers[0].manual, true);
  assert.equal(seq.markers[0].longSpeech, true);
  assert.equal(seq.markers[1].longSpeech, false);
  assert.equal(seq.markers[1].listen, true);
  assert.equal(all[0].listen, undefined);
  assert.equal(signature(all), signature(cues));
});

import { recordingFrame, pointerAt } from "./src/recording.ts";
import { selectionEdge, zoomLimit } from "./src/viewport.ts";
import { peak } from "./src/waveform.ts";

test("Full zoom exposes single frames on both short and long recordings", () => {
  for (const frames of [750, 18000, 216000]) {
    const view = 1152;
    const width = view * 2 ** zoomLimit(view, frames);
    assert.ok(Math.abs(width / frames - 32) < 0.001);
    assert.equal(frameAt(32, 0, view, width, frames), 1);
    assert.equal(
      selectionEdge(32, 0, view, width, frames, [{ point: 0 }], false, 0).frame,
      1,
    );
    assert.equal(
      selectionEdge(view, width - view, view, width, frames, []).frame,
      frames,
    );
  }
});
test("Selection uses nearest actual joint, never a hidden cut or a point behind its anchor", () => {
  const seq = compose(
    [
      { start: 20, end: 30, enabled: true },
      { start: 40, end: 55, enabled: false },
    ],
    100,
    [70],
  );
  const edge = (px, bypass = false, anchor) =>
    selectionEdge(px, 0, 900, 900, 90, seq.joints, bypass, anchor);
  assert.deepEqual(edge(206), { frame: 20, snapped: true });
  assert.deepEqual(edge(206, true), { frame: 21, snapped: false });
  assert.deepEqual(edge(206, false, 20), { frame: 21, snapped: false });
  assert.deepEqual(edge(594), { frame: 60, snapped: true });
  assert.deepEqual(edge(306), { frame: 31, snapped: false });
  assert.deepEqual(edge(899), { frame: 90, snapped: true });
});
test("Cursor, jumps and timeline images reference original frames exactly once", () => {
  const map = [
    [0, 10, 60],
    [60, 100, 90],
  ];
  const seq = compose([{ start: 50, end: 72, enabled: true }], 150, [60]);
  assert.equal(recordingFrame(map, 59), 69);
  assert.equal(recordingFrame(map, 60), 100);
  assert.equal(recordingFrame(map, seq.source(49)), 59);
  assert.equal(recordingFrame(map, seq.source(50)), 112);
  assert.equal(recordingFrame(undefined, 50), 50);
  const pointer = {
    size: 20,
    events: [
      [0, 0, 1, 2],
      [111, 20, 3, 4],
      [115, 40, 5, 6],
    ],
  };
  assert.deepEqual(pointerAt(pointer, 112), [111, 20, 3, 4]);
  assert.deepEqual(pointerAt(pointer, 115), [115, 40, 5, 6]);
});
test("Speech rises from the baseline and silence stays flat at fine zoom", () => {
  const wave = [-80, -80, -36, -10, -80];
  assert.equal(peak(wave, 0, 1), 0);
  assert.ok(peak(wave, 2, 3) < peak(wave, 3, 4));
  assert.ok(peak(wave, 0, 5) > 0);
  assert.ok(peak(wave, 2.2, 2.3) > 0);
  assert.equal(peak([], 0, 1), 0);
});

import { recordingPosition, mediaBase } from "./src/recording.ts";
test("Overlapping local times switch to the right video, pointer and thumbnail", () => {
  const map = [
    [0, 30, 90, 0],
    [90, 10, 60, 1],
    [150, 12, 35, 0],
    [185, 0, 45, 2],
  ];
  const seq = compose(
    [{ start: 87, end: 98, enabled: true }],
    230,
    [90, 150, 185],
  );
  assert.deepEqual(recordingPosition(map, seq.source(86)), {
    slot: 0,
    frame: 116,
  });
  assert.deepEqual(recordingPosition(map, seq.source(87)), {
    slot: 1,
    frame: 18,
  });
  assert.deepEqual(recordingPosition(map, 149), { slot: 1, frame: 69 });
  assert.deepEqual(recordingPosition(map, 150), { slot: 0, frame: 12 });
  assert.deepEqual(recordingPosition(map, 185), { slot: 2, frame: 0 });
  assert.deepEqual(recordingPosition([[0, 17, 40]], 2), { slot: 0, frame: 19 });
  assert.equal(mediaBase("/job/", 2, true), "/job/media/2/");
  assert.equal(mediaBase("/job/", 0, false), "/job/");
});

import { openingTarget, visibleTiles } from "./src/overview.ts";
test("Open at output zero even when a long suggested cut is far from the start", () => {
  const seq = compose(
    [
      { start: 0, end: 9, enabled: true },
      { start: 609, end: 730, enabled: true },
    ],
    1200,
  );
  const initial = (cut) => {
    const index = openingTarget(cut, seq.points.length);
    return index === null ? 0 : seq.points[index];
  };
  assert.equal(initial(null), 0);
  assert.equal(seq.source(initial(null)), 9);
  assert.equal(initial("2"), 600);
  for (const bad of ["0", "-1", "1.2", "NaN", "3"])
    assert.equal(initial(bad), 0);
});
test("First paint needs all visible sources, excludes removed clips and deduplicates samples", () => {
  const seq = compose(
    [{ start: 120, end: 240, enabled: true }],
    360,
    [120, 240],
  );
  const map = [
    [0, 0, 120, 0],
    [120, 0, 120, 1],
    [240, 120, 120, 2],
  ];
  assert.deepEqual(visibleTiles(seq, map, 30, 960, 0, 960, 180), [
    [0, 0],
    [2, 1],
  ]);
  assert.deepEqual(visibleTiles(seq, map, 30, 960, 480, 480, 180), [[2, 1]]);
  assert.deepEqual(visibleTiles(seq, map, 30, 1, 0, 1, 0), []);
});

test("Backspace overrides locked and nested edits without deleting hidden time twice", () => {
  const old = [
    {
      start: 10,
      end: 15,
      enabled: true,
      editId: "old",
      locked: true,
      covered: [{ start: 11, end: 12, enabled: false, locked: true }],
    },
    { start: 19, end: 21, enabled: false, locked: true },
  ];
  const seq = compose(old, 40);
  const manual = {
    ...originalRange(seq, { start: 8, end: 20 }),
    editId: "new",
    enabled: true,
    locked: true,
  };
  assert.throws(() => insertEdits(old, [manual]), /protectConflict/);
  const updated = insertEdits(old, [manual], "manual");
  assert.equal(compose(updated, 40).total, seq.total - 12);
  assert.deepEqual(removeEdit(JSON.parse(JSON.stringify(updated)), "new"), old);
});

test("Partial manual override preserves the locked speech on each side through save and undo", () => {
  const old = [{ start: 10, end: 30, enabled: false, locked: true }];
  const manual = {
    start: 13,
    end: 26,
    enabled: true,
    editId: "a",
    locked: true,
  };
  const updated = insertEdits(old, [manual], "manual");
  assert.deepEqual(
    updated.map((c) => [c.start, c.end, c.enabled, c.locked]),
    [
      [10, 13, false, true],
      [13, 26, true, true],
      [26, 30, false, true],
    ],
  );
  assert.throws(
    () => insertEdits(updated, [{ start: 11, end: 12, enabled: true }]),
    /protectConflict/,
  );
  assert.deepEqual(removeEdit(JSON.parse(JSON.stringify(updated)), "a"), old);
});

test("Selection review extends an adjacent pause and restores it on undo", () => {
  const pause = { start: 40, end: 75, kind: "停顿", enabled: true };
  const correction = {
    start: 21,
    end: 40,
    kind: "残留半句",
    enabled: true,
    editId: "extra",
    locked: true,
  };
  const retake = insertEdits(
    [pause],
    [{ ...correction, kind: "重录", selectionRun: "20260101-120000-000000" }],
  );
  assert.equal(retake.length, 1);
  assert.equal(retake[0].selectionRun, "20260101-120000-000000");
  assert.deepEqual(removeEdit(retake, "extra"), [pause]);
  const result = insertEdits([pause], [correction]);
  assert.equal(result.length, 1);
  assert.equal(result[0].end, 75);
  assert.equal(compose(result, 100).total, 46);
  assert.deepEqual(removeEdit(result, "extra"), [pause]);
  assert.equal(
    insertEdits([{ ...pause, locked: true }], [correction]).length,
    2,
  );
});
