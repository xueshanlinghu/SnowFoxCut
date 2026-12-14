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
