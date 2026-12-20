import { clamp, compose, isLocked, type Cut, type Sequence } from "./model.ts";
import { insertEdits, type Range } from "./editing.ts";
export type ReviewRequest = {
  scope: "all" | "focus";
  groups: string[];
  action: "preview" | "cut";
};
export type Draft = {
  items: Cut[];
  index: number;
  bounds: Range;
  origin: string;
  autoCount: number;
};
export type Preview = {
  timeline: Sequence;
  start: number;
  end: number;
  returnFrame: number;
};
export type ReviewTrack = {
  items: Range[];
  checked: boolean[];
  index: number;
  bounds: Range;
  focus: (index: number) => void;
  resize: (side: keyof Range, f: number) => number;
  cancel: () => void;
  apply: () => void;
  count: number;
  autoCount: number;
};
export function limits(d: Draft, cuts: Cut[], seq: Sequence) {
  const c = d.items[d.index];
  let lo = d.bounds.start,
    hi = d.bounds.end;
  for (const other of [
    ...cuts.filter((c) => c.enabled || isLocked(c)),
    ...d.items,
  ]) {
    if (other.end <= c.start) lo = Math.max(lo, other.end);
    if (other.start >= c.end) hi = Math.min(hi, other.start);
  }
  for (const seam of seq.seams) {
    const at = seq.source(seam.point);
    if (at <= c.start) lo = Math.max(lo, at);
    if (at >= c.end) hi = Math.min(hi, at);
  }
  return { start: lo, end: hi };
}
export function resizeDraft(
  d: Draft,
  cuts: Cut[],
  seq: Sequence,
  side: keyof Range,
  f: number,
) {
  const c = d.items[d.index],
    bound = limits(d, cuts, seq);
  const next =
    side === "start"
      ? clamp(f, bound.start, c.end - 1)
      : clamp(f, c.start + 1, bound.end);
  return {
    ...d,
    items: d.items.map((item, i) =>
      i === d.index ? { ...item, [side]: next } : item,
    ),
  };
}
export function draftPreview(
  d: Draft,
  cuts: Cut[],
  frames: number,
  seq: Sequence,
  radius: number,
  kind: "before" | "after" | "all" | "only",
): Preview {
  const c = d.items[d.index],
    all = kind === "all";
  const selected = all
    ? d.items.filter((i) => i.enabled)
    : kind === "after"
      ? [{ ...c, enabled: true }]
      : [];
  const timeline = selected.length
    ? compose(insertEdits(cuts, selected), frames)
    : seq;
  const a = all ? d.bounds.start : c.start,
    b = all ? d.bounds.end : c.end;
  const context = kind === "only" ? 0 : radius;
  return {
    timeline,
    start: Math.max(0, timeline.output(a) - context),
    end: Math.min(timeline.total, timeline.output(b) + context),
    returnFrame: seq.output(c.start),
  };
}
