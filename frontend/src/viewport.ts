import { clamp } from "./model.ts";

// CSS pixels in the track viewport, independent of display scale and devicePixelRatio.
export function scrollGeometry(viewport: number, width: number, left: number) {
  const max = Math.max(0, width - viewport);
  const thumb = Math.min(viewport, Math.max(38, (viewport * viewport) / width));
  const travel = viewport - thumb;
  const offset = max ? clamp(left / max, 0, 1) * travel : 0;
  function position(pixel: number) {
    return travel ? clamp(pixel / travel, 0, 1) * max : 0;
  }
  return { max, thumb, offset, position };
}

export function frameAt(
  pixel: number,
  left: number,
  viewport: number,
  width: number,
  total: number,
) {
  return clamp(
    Math.round(((left + clamp(pixel, 0, viewport)) * total) / width),
    0,
    total - 1,
  );
}

export function zoomLeft(
  left: number,
  viewport: number,
  width: number,
  nextWidth: number,
  playhead: number,
) {
  const inside = playhead >= left && playhead <= left + viewport;
  const anchor = inside ? playhead - left : viewport / 2;
  return clamp(
    ((left + anchor) * nextWidth) / width - anchor,
    0,
    nextWidth - viewport,
  );
}

// The zoom limit is physical, so long recordings have the same precision as short ones.
export const framePixels = 32;
export function zoomLimit(viewport: number, total: number) {
  return Math.max(0, Math.log2((total * framePixels) / Math.max(viewport, 1)));
}

export function selectionEdge(
  pixel: number,
  left: number,
  viewport: number,
  width: number,
  total: number,
  joints: { point: number }[],
  bypass = false,
  anchor?: number,
) {
  const scale = width / total;
  const position = left + clamp(pixel, 0, viewport);
  const raw = clamp(Math.round(position / scale), 0, total);
  if (bypass) return { frame: raw, snapped: false };
  let best = raw,
    distance = 7;
  for (const point of [0, ...joints.map((j) => j.point), total]) {
    if (
      point === anchor ||
      (anchor !== undefined && (raw - anchor) * (point - anchor) <= 0)
    )
      continue;
    if (point * scale < left - 0.5 || point * scale > left + viewport + 0.5)
      continue;
    const d = Math.abs(point * scale - position);
    if (d < distance) {
      best = point;
      distance = d;
    }
  }
  return { frame: best, snapped: distance < 7 };
}
