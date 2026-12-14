import type { Cut, Sequence } from "./model.ts";
import { playbackSpans } from "./playback.ts";

// Use edited frames for the entire playlist, including kept suggestions.
// A kept suggestion plays in place. Never simulate deleting a protected take.
export function playlist(
  seq: Sequence,
  cuts: Cut[],
  fps: number,
  seconds: number,
) {
  const radius = Math.round(fps * seconds);
  let offset = 0;
  const clips = cuts.flatMap((cut, index) => {
    if (!cut.listen) return [];
    const center = seq.points[index];
    const start = Math.max(0, center - radius),
      end = Math.min(seq.total, center + radius);
    const item = { index, start, end, offset };
    offset += end - start;
    return [item];
  });
  const spans = clips.flatMap(({ start, end }) =>
    playbackSpans(seq, start, end),
  );
  function at(position: number) {
    let slot = clips.length - 1;
    while (slot >= 0 && clips[slot].offset > position) slot--;
    const c = clips[slot];
    if (!c || position >= offset) return null;
    const frame = c.start + position - c.offset;
    return { slot, index: c.index, frame, raw: seq.source(frame) };
  }
  return { clips, spans, at, total: offset };
}
