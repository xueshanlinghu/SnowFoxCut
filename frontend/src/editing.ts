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
        : c.kind.includes("重录") ||
          c.kind === "旁人说话" ||
          c.kind === "残留半句")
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
export function insertEdits(
  cuts: Cut[],
  items: Cut[],
  mode: "manual" | "agent" = "agent",
) {
  let next = [...cuts];
  for (const item of items) {
    // A confirmed fragment can extend an automatic pause. Store the old
    // decision so restoring the fragment keeps the existing pause edit.
    const covered = next.filter(
      (c) =>
        (c.start < item.end && c.end > item.start) ||
        (mode === "agent" &&
          (item.kind === "残留半句" || item.kind === "重录") &&
          c.start === item.end &&
          c.kind === "停顿" &&
          c.enabled &&
          !isLocked(c) &&
          !c.editId),
    );
    if (mode === "agent" && covered.some(isLocked))
      throw Error("protectConflict");
    if (mode === "agent" && covered.some((c) => c.editId && c.enabled))
      throw Error("选区跨过已添加的切口，请分两次剪去。");
    const group = { ...item, covered };
    next = next.filter((c) => !covered.includes(c));
    for (const old of covered) {
      if (old.enabled) {
        group.start = Math.min(group.start, old.start);
        group.end = Math.max(group.end, old.end);
      } else if (isLocked(old) && item.editId) {
        // Only the selected frames override a keep decision. Its untouched
        // edges stay protected and are folded back into the original on undo.
        const remainder = {
          ...old,
          editId: undefined,
          covered: undefined,
          locked: true,
          remainderOf: item.editId,
        };
        if (old.start < item.start)
          next.push({ ...remainder, end: item.start });
        if (old.end > item.end) next.push({ ...remainder, start: item.end });
      }
    }
    next.push(group);
  }
  return next.sort((a, b) => a.start - b.start);
}
export function removeEdit(cuts: Cut[], id: string) {
  if (!cuts.some((c) => c.editId === id)) return cuts;
  return cuts
    .filter((c) => c.remainderOf !== id)
    .flatMap((c) => (c.editId === id ? (c.covered ?? []) : [c]))
    .sort((a, b) => a.start - b.start);
}
