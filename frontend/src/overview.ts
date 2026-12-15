import { recordingPosition, type RecordingMap } from "./recording.ts";
import type { Sequence } from "./model.ts";

export type Tile = [slot: number, index: number];
export function visibleTiles(
  seq: Sequence,
  mapping: RecordingMap | undefined,
  fps: number,
  width: number,
  scroll: number,
  viewport: number,
  height: number,
) {
  const video = Math.floor((height - 48) * 0.54);
  const tile = (video * 16) / 9,
    scale = width / seq.total;
  if (tile <= 0 || viewport < 2) return [];
  const samples = new Map<string, Tile>();
  for (const clip of seq.clips) {
    const x = clip.at * scale - scroll;
    const end = (clip.at + clip.length) * scale - scroll;
    if (x >= viewport || end <= 0) continue;
    for (
      let k = Math.floor(Math.max(0, -x) / tile);
      x + k * tile < Math.min(viewport, end);
      k++
    ) {
      const sx = x + k * tile;
      const raw = Math.min(
        clip.to - 1,
        clip.from + (sx - x + Math.min(tile, end - sx) / 2) / scale,
      );
      const pos = recordingPosition(mapping, raw);
      const index = Math.max(0, Math.floor(pos.frame / fps / 4));
      samples.set(pos.slot + "/" + index, [pos.slot, index]);
    }
  }
  return Array.from(samples.values());
}
export function openingTarget(cut: string | null, count: number) {
  const index = Number(cut) - 1;
  return Number.isInteger(index) && index >= 0 && index < count ? index : null;
}
