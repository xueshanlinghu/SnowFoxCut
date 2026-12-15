// Three clocks: output after user edits, imported project, and each recording.
export type RecordingMap = (
  [number, number, number] | [number, number, number, number]
)[];
export type PointerData = {
  size: number;
  events: [frame: number, sprite: number, x: number, y: number][];
};
function atOrBefore(rows: number[][], frame: number) {
  let lo = 0,
    hi = rows.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (rows[mid][0] <= frame) lo = mid + 1;
    else hi = mid;
  }
  return lo - 1;
}
export function recordingPosition(
  map: RecordingMap | undefined,
  frame: number,
) {
  if (!map?.length) return { slot: 0, frame };
  const [at, offset, length, slot = 0] =
    map[Math.max(0, atOrBefore(map, frame))];
  return {
    slot,
    frame: offset + Math.min(length - 1, Math.max(0, frame - at)),
  };
}
export function recordingFrame(map: RecordingMap | undefined, frame: number) {
  return recordingPosition(map, frame).frame;
}
export function mediaBase(root: string, slot: number, multi: boolean) {
  return multi ? root + "media/" + slot + "/" : root;
}
export function pointerAt(data: PointerData, frame: number) {
  return data.events[atOrBefore(data.events, frame)];
}
