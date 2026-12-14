import { isLocked, type Cut, type Sequence } from "./model.ts";
export type Range = { start: number; end: number };
export const rates = [1, 1.5, 2, 3, 4];
export function nextRate(previous: number, direction: -1 | 1) {
  if (Math.sign(previous) !== direction) return direction;
  return (
    direction *
    rates[Math.min(rates.length - 1, rates.indexOf(Math.abs(previous)) + 1)]
  );
}
export function upcoming(points: number[], visible: number[], frame: number) {
  return visible.find((i) => points[i] >= frame) ?? visible.at(-1) ?? -1;
}
export function matches(c: Cut, f: string) {
  return (
    f === "全部" ||
    (f === "建议试听"
      ? !!c.listen
      : f === "待复核"
        ? c.review
        : c.kind.includes("重录") || c.kind === "旁人说话")
  );
}
// Both endpoints are output boundaries, never include hidden material at either edge.
export function originalRange(seq: Sequence, range: Range) {
  if (
    range.start < 0 ||
    range.end > seq.total ||
    range.end <= range.start ||
    range.end - range.start >= seq.total
  )
    throw Error("请选择部分成片，至少保留一帧。");
  return { start: seq.source(range.start), end: seq.source(range.end - 1) + 1 };
}
export function insertEdits(cuts: Cut[], items: Cut[]) {
  let next = [...cuts];
  for (const item of items) {
    const touching = next.filter(
      (c) => c.end >= item.start && c.start <= item.end,
    );
    if (
      touching.some(
        (c) =>
          c.editId && c.enabled && c.start < item.end && c.end > item.start,
      )
    )
      throw Error("选区跨过已添加的切口，请分两次剪去。");
    const covered = touching.filter(
      (c) => c.start < item.end && c.end > item.start,
    );
    if (covered.some(isLocked)) throw Error("protectConflict");
    const group = { ...item, covered };
    for (const old of covered)
      if (old.enabled) {
        group.start = Math.min(group.start, old.start);
        group.end = Math.max(group.end, old.end);
      }
    next = next.filter((c) => !covered.includes(c));
    next.push(group);
  }
  return next.sort((a, b) => a.start - b.start);
}
export function removeEdit(cuts: Cut[], id: string) {
  return cuts
    .flatMap((c) => (c.editId === id ? (c.covered ?? []) : [c]))
    .sort((a, b) => a.start - b.start);
}
