import { txt as tr } from "./i18n";
import { keys, mac } from "./platform";
import { useTranslation } from "react-i18next";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  AudioLines,
  LockKeyhole,
  Film,
  Maximize2,
  Minus,
  Plus,
  Redo2,
  Undo2,
} from "lucide-react";
import { visibleTiles } from "./overview";
import { useOverview, type Thumbnail } from "./useOverview";
import { peak } from "./waveform";
import { recordingPosition, mediaBase, type RecordingMap } from "./recording";
import {
  frameAt,
  scrollGeometry,
  zoomLeft,
  zoomLimit,
  selectionEdge,
} from "./viewport";
import { clamp, pad, time, type Sequence } from "./model";
import type { Range } from "./editing";
import type { ReviewTrack } from "./selectionReview";
type Props = {
  review?: ReviewTrack;
  linked: boolean;
  mapping?: RecordingMap;
  recordings?: number;
  firstPicture: boolean;
  opening: boolean;
  loadError: string;
  retryOpen: () => void;
  onPaint: (ok: boolean) => void;
  onLoadFailure: (error: string) => void;
  fitKey: number;
  range: Range | null;
  setRange: (value: Range | null) => void;
  manual: () => void;
  localReview: () => void;
  locked: boolean;
  job: string;
  seq: Sequence;
  fps: number;
  wave: number[];
  frame: number;
  dark: boolean;
  seek: (f: number, scrubbing?: boolean) => void;
  select: (i: number) => void;
  active: number;
  playing: boolean;
  undo?: () => void;
  redo?: () => void;
};

function paint(
  canvas: HTMLCanvasElement,
  p: Props,
  strips: HTMLImageElement[],
  overview: Map<string, Thumbnail> | undefined,
  width: number,
  scroll: number,
) {
  const { seq, fps, wave, dark } = p;
  const w = canvas.clientWidth,
    h = canvas.clientHeight,
    dpr = window.devicePixelRatio;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const g = canvas.getContext("2d")!;
  g.scale(dpr, dpr);
  const scale = width / seq.total;
  const pos = (f: number) => f * scale - scroll;
  const ruler = 42,
    gap = 6,
    video = Math.floor((h - ruler - gap) * 0.54),
    audioY = ruler + video + gap,
    ah = h - audioY;
  const step =
    [
      1, 2, 5, 10, 15, 30, 60, 150, 300, 450, 900, 1800, 3600, 5400, 9000,
      18000,
    ].find((n) => n * scale >= 86) ?? 36000;
  const minor =
    scale >= 9 ? 1 : step % 5 === 0 ? step / 5 : step % 2 === 0 ? step / 2 : 1;
  g.font = "12px -apple-system,system-ui";
  g.textBaseline = "middle";
  for (
    let f = Math.floor(scroll / scale / minor) * minor;
    f <= Math.min(seq.total, (scroll + w) / scale);
    f += minor
  ) {
    const x = Math.floor(pos(f)) + 0.5,
      big = f % step === 0;
    g.fillStyle = dark ? "#66717f" : "#c6cbd2";
    g.fillRect(x, ruler - (big ? 8 : 4), 1, big ? 8 : 4);
    if (big && x >= 0 && x < w - (step < fps ? 62 : 36)) {
      g.fillStyle = dark ? "#c2c8d2" : "#626c7b";
      g.fillText(time(f, fps, step < fps), x + 2, 25);
    }
  }
  seq.clips.forEach((c, i) => {
    const x = pos(c.at),
      end = pos(c.at + c.length),
      cw = end - x;
    if (x > w || end < 0) return;
    const x0 = Math.max(0, x),
      x1 = Math.min(w, end);
    g.save();
    g.beginPath();
    g.rect(x, ruler, cw, video);
    g.clip();
    g.fillStyle = dark ? "#2c3745" : "#dce4ef";
    g.fillRect(x0, ruler, x1 - x0, video);
    const tile = (video * 16) / 9;
    if (tile > 0 && (strips.length || overview)) {
      for (let k = Math.floor((x0 - x) / tile); x + k * tile < x1; k++) {
        const sx = x + k * tile;
        const raw = Math.min(
          c.to - 1,
          c.from + (sx - x + Math.min(tile, end - sx) / 2) / scale,
        );
        const pos = recordingPosition(p.mapping, raw);
        const strip = strips[pos.slot];
        const index = Math.max(0, Math.floor(pos.frame / fps / 4));
        let thumb = overview?.get(pos.slot + "/" + index);
        // A zoom can expose a new tile before its sample arrives. Keep the
        // nearest available still from the same recording during that request.
        if (!thumb && !strip && overview && !p.opening) {
          let distance = Infinity;
          for (const [id, value] of overview) {
            const [slot, n] = id.split("/").map(Number);
            if (slot === pos.slot && Math.abs(n - index) < distance) {
              thumb = value;
              distance = Math.abs(n - index);
            }
          }
        }
        const image = thumb?.sheet ?? strip;
        if (!image?.width) continue;
        const n = thumb?.index ?? index;
        g.drawImage(
          image,
          (n % 12) * 176,
          Math.floor(n / 12) * 99,
          176,
          99,
          sx - (cw < tile ? (tile - cw) * 0.5 : 0),
          ruler,
          tile + 0.5,
          video,
        );
      }
    }
    if (cw > 66) {
      const left = x + 5;
      g.fillStyle = "rgba(26,33,44,.76)";
      g.beginPath();
      g.roundRect(left, ruler + 5, 51, 18, 4);
      g.fill();
      g.fillStyle = "#fff";
      g.font = "500 11px system-ui";
      g.fillText(tr("片段") + " " + pad(i + 1), left + 5, ruler + 14);
    }
    g.restore();
    g.fillStyle = dark ? "#213f69" : "#d8e8ff";
    g.fillRect(x0, audioY, x1 - x0, ah);
    g.fillStyle = dark ? "#79b2ff" : "#548cd9";
    for (let px = Math.floor(x0); px < x1; px++) {
      const begin = c.from + Math.max(0, (px - x) / scale);
      const stop = Math.min(c.to, c.from + (px + 1 - x) / scale);
      const level = peak(wave, (begin * 100) / fps, (stop * 100) / fps);
      const length = Math.max(1, level * (ah - 2));
      g.fillRect(px, h - length, 1, length);
    }
    g.strokeStyle = dark ? "#536273" : "#b7c6d8";
    g.lineWidth = 1;
    g.strokeRect(x + 0.5, ruler + 0.5, cw - 1, video - 1);
  });
  if (scale >= 12) {
    g.fillStyle = dark ? "#ffffff1a" : "#17448320";
    for (let f = Math.ceil(scroll / scale); f <= (scroll + w) / scale; f++)
      g.fillRect(Math.round(pos(f)), ruler, 1, h - ruler);
  }
  for (const c of seq.clips.slice(0, -1)) {
    const x = Math.round(pos(c.at + c.length));
    if (x < 0 || x > w) continue;
    const selected = c.index === p.active;
    const listen = seq.markers[c.index]?.listen;
    g.fillStyle = dark ? "#111722" : "white";
    g.fillRect(x - 2, ruler, 4, h - ruler);
    g.fillStyle =
      c.index < 0
        ? dark
          ? "#90a9ba"
          : "#466578"
        : selected
          ? "#2563eb"
          : dark
            ? "#9faebe"
            : "#657183";
    if (listen) g.fillStyle = dark ? "#f7afff" : "#9a37ac";
    g.fillRect(x - 1, ruler - 4, selected || listen ? 2 : 1, h - ruler + 4);
    g.beginPath();
    g.moveTo(x - (selected ? 7 : 4), ruler - 6);
    g.lineTo(x + (selected ? 7 : 4), ruler - 6);
    g.lineTo(x, ruler);
    g.fill();
  }
}
function layoutMarkers(
  linked: boolean,
  seq: Sequence,
  width: number,
  scroll: number,
  viewport: number,
) {
  const items = [
    ...seq.markers.map((m) => ({
      ...m,
      label:
        tr("复核") +
        " " +
        pad(m.index + 1) +
        " · " +
        tr(m.kind) +
        " · " +
        tr(m.state) +
        (m.locked ? " · " + tr("protectedHint") : "") +
        (m.longSpeech
          ? tr(" · 重点试听 · 含较长讲解")
          : m.listen
            ? tr(" · 建议试听")
            : ""),
    })),
    ...seq.seams.map((m, i) => ({
      ...m,
      index: -1 - i,
      kind: "接缝",
      listen: false,
      manual: false,
      locked: false,
      longSpeech: false,
      state: "接缝",
      label: linked ? tr("Camtasia 已有切点") : tr("原录素材接缝"),
    })),
  ].sort((a, b) => a.point - b.point);
  const spacing = items.some((m) => m.locked) ? 39 : 28;
  const occupied = [-spacing, -spacing];
  const result = items
    .map((m) => ({ ...m, at: (m.point * width) / seq.total - scroll }))
    .filter((m) => m.at >= -1 && m.at <= viewport + 1)
    .map((m) => {
      const raw = clamp(m.at, spacing / 2, viewport - spacing / 2);
      const row =
        occupied[0] + spacing <= raw || occupied[0] < occupied[1] ? 0 : 1;
      const x = Math.max(raw, occupied[row] + spacing);
      occupied[row] = x;
      return { ...m, x, row };
    });
  // Pack close neighbours from both sides so late markers stay selectable.
  const limit = [viewport - spacing / 2, viewport - spacing / 2];
  for (let i = result.length - 1; i >= 0; i--) {
    const m = result[i];
    m.x = Math.max(spacing / 2, Math.min(m.x, limit[m.row]));
    limit[m.row] = m.x - spacing;
  }
  return result;
}
export function Timeline(p: Props) {
  const { i18n } = useTranslation();
  const ruler = useRef<HTMLCanvasElement>(null);
  const tracks = useRef<HTMLDivElement>(null);
  const [viewport, setViewport] = useState(1);
  const [height, setHeight] = useState(0);
  const review = p.review;
  const activeRange = review?.items[review.index] ?? p.range;
  const [zoom, setZoom] = useState(0);
  const [left, setLeft] = useState(0);
  const [strips, setStrips] = useState<HTMLImageElement[]>([]);
  const [hover, setHover] = useState<{ x: number; label: string } | null>(null);
  const { seq, fps, frame, playing } = p;
  const limit = zoomLimit(viewport, seq.total);
  const level = zoom >= limit - 0.0001 ? limit : zoom;
  const width = viewport * 2 ** level;
  const [snap, setSnap] = useState<number | null>(null);
  const scroll = clamp(left, 0, width - viewport);
  const x = (frame * width) / seq.total;
  const bar = scrollGeometry(viewport, width, scroll);
  const headX = x - scroll;
  const grab = useRef<{ id: number; offset: number } | null>(null);
  const drag = useRef<{
    id: number;
    start: number;
    offset: number;
    pixel: number;
    left: number;
    last: number;
    at: number;
    joint?: number;
    anchor?: number;
    handle?: string;
    bypass: boolean;
    moved: boolean;
  } | null>(null);
  const tick = useRef(0);
  const follow = useRef(true);
  const lastActive = useRef(p.active);
  const [dragging, setDragging] = useState(false);
  const allLoaded = strips.filter(Boolean).length === (p.recordings ?? 1);
  const samples = useMemo(
    () =>
      allLoaded
        ? []
        : visibleTiles(seq, p.mapping, fps, width, scroll, viewport, height),
    [allLoaded, seq, p.mapping, fps, width, scroll, viewport, height],
  );
  const overview = useOverview(p.job, samples, p.opening, allLoaded);
  const canDraw =
    overview.complete && !overview.error && p.wave.length > 0 && p.firstPicture;
  useEffect(() => {
    if (overview.error && p.opening) p.onLoadFailure("thumbnailError");
  }, [overview.error, p.opening, p.onLoadFailure]);

  useEffect(() => {
    if (p.opening) return;
    let cancelled = false;
    let loading: HTMLImageElement | undefined;
    const count = p.recordings ?? 1;
    // Limit work in flight. A tab switch must not leave a queue of old thumbnail
    // requests holding the browser's connections to the local media server.
    function next(i: number) {
      if (cancelled || i >= count) return;
      const img = (loading = new Image());
      img.fetchPriority = "low";
      img.onload = () => {
        if (cancelled) return;
        setStrips((old) => {
          const result = old.slice();
          result[i] = img;
          return result;
        });
        next(i + 1);
      };
      img.onerror = () => next(i + 1);
      img.src = mediaBase("/" + p.job + "/", i, !!p.recordings) + "strip";
    }
    const timer = window.setTimeout(() => next(0), 100);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      if (loading) {
        loading.onload = null;
        loading.onerror = null;
        loading.removeAttribute("src");
      }
    };
  }, [p.job, p.recordings, p.opening]);
  useLayoutEffect(() => {
    const canvas = ruler.current!;
    const obs = new ResizeObserver(() => {
      setViewport(Math.max(1, canvas.clientWidth));
      setHeight(canvas.clientHeight);
    });
    obs.observe(canvas);
    return () => obs.disconnect();
  }, []);
  const oldSize = useRef({ viewport, width });
  useLayoutEffect(() => {
    const previous = oldSize.current;
    if (previous.viewport !== viewport) {
      setLeft((v) => clamp((v * width) / previous.width, 0, width - viewport));
    }
    oldSize.current = { viewport, width };
  }, [viewport, width]);
  function change(z: number) {
    if (drag.current || grab.current) return;
    const next = clamp(z, 0, limit);
    setLeft(zoomLeft(scroll, viewport, width, viewport * 2 ** next, x));
    setHover(null);
    setZoom(next);
  }
  useEffect(() => {
    if (p.fitKey) change(0);
  }, [p.fitKey]);
  const viewChanging = useRef(false);
  const previousView = useRef<{ zoom: number; left: number } | null>(null);
  function fitReview() {
    if (!review) return;
    const { start, end } = review.bounds;
    const span = end - start + fps * 4;
    const next = clamp(Math.log2(seq.total / span), 0, limit);
    const pixels = viewport * 2 ** next;
    setZoom(next);
    setLeft(
      clamp(
        (((start + end) / 2) * pixels) / seq.total - viewport / 2,
        0,
        pixels - viewport,
      ),
    );
  }
  useLayoutEffect(() => {
    viewChanging.current = true;
    if (review && !previousView.current) {
      previousView.current = { zoom: level, left: scroll };
      fitReview();
    } else if (!review && previousView.current) {
      setZoom(previousView.current.zoom);
      setLeft(previousView.current.left);
      previousView.current = null;
    }
  }, [!!review]);
  function panTo(value: number) {
    follow.current = false;
    setHover(null);
    setLeft(clamp(value, 0, bar.max));
  }
  useLayoutEffect(() => {
    if (viewChanging.current) {
      viewChanging.current = false;
      return;
    }
    if (grab.current || drag.current) return;
    if (!playing || p.active !== lastActive.current) follow.current = true;
    lastActive.current = p.active;
    const tolerance = width / (2 * seq.total);
    if (
      follow.current &&
      (x < scroll - tolerance || x > scroll + viewport + tolerance)
    ) {
      setLeft(clamp(x - viewport * (playing ? 0.25 : 0.5), 0, bar.max));
    }
    // A manual pan must not seek the video or snap back to a paused playhead.
  }, [frame, playing, p.active, seq, !!review]);
  useLayoutEffect(() => {
    if (p.opening && !canDraw) {
      p.onPaint(false);
      return;
    }
    const canvas = ruler.current!;
    if (
      !canvas.clientWidth ||
      !canvas.clientHeight ||
      viewport !== canvas.clientWidth ||
      height !== canvas.clientHeight
    ) {
      if (p.opening) p.onPaint(false);
      return;
    }
    paint(
      canvas,
      p,
      strips,
      allLoaded ? undefined : overview.images,
      width,
      scroll,
    );
    if (p.opening && canDraw) p.onPaint(true);
  }, [
    p.opening,
    canDraw,
    overview.revision,
    allLoaded,
    p.onPaint,
    strips,
    width,
    scroll,
    p.dark,
    p.active,
    seq,
    p.wave,
    viewport,
    height,
    i18n.language,
  ]);
  useEffect(() => () => cancelAnimationFrame(tick.current), []);

  useLayoutEffect(() => {
    const element = tracks.current!;
    function wheel(e: WheelEvent) {
      if (drag.current || grab.current) return;
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        change(level + (e.deltaY < 0 ? 0.25 : -0.25));
      } else if (bar.max > 0) {
        e.preventDefault();
        const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? viewport : 1;
        const delta =
          Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
        follow.current = false;
        setHover(null);
        setLeft((v) => clamp(v + delta * unit, 0, bar.max));
      }
    }
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, [level, viewport, scroll, x, limit]);

  function jointAt(px: number) {
    return seq.joints.find(
      (j) =>
        j.index >= 0 &&
        Math.abs((j.point * width) / seq.total - scroll - px) < 5,
    );
  }
  function tooltip(e: React.PointerEvent) {
    const rect = ruler.current!.getBoundingClientRect();
    const xx = e.clientX - rect.left;
    const f = frameAt(xx, scroll, viewport, width, seq.total);
    const joint = jointAt(xx);
    const clip = seq.clipAt(f);
    const label =
      joint && e.clientY - rect.top > 33
        ? tr("复核") +
          " " +
          pad(joint.index + 1) +
          " · " +
          time(joint.point, fps)
        : tr("片段") +
          " " +
          pad(seq.clips.indexOf(clip) + 1) +
          " · " +
          time(f, fps);
    setHover({ x: clamp(xx, 85, viewport - 85), label });
  }

  // One seek per paint. Keep tracking while held outside either end of the viewport.
  function scrub(now: number) {
    tick.current = 0;
    const d = drag.current;
    if (!d) return;
    const over = d.pixel - clamp(d.pixel, 0, viewport);
    if (over && bar.max && d.moved) {
      const dt = clamp(now - d.at, 1, 40) / 1000;
      const speed = Math.sign(over) * Math.min(1500, 150 + Math.abs(over) * 22);
      d.left = clamp(d.left + speed * dt, 0, bar.max);
      setLeft(d.left);
      if (speed < 0 ? d.left > 0 : d.left < bar.max)
        tick.current = requestAnimationFrame(scrub);
    }
    d.at = now;
    const f =
      d.anchor !== undefined && d.moved
        ? updateRange(d.anchor, d.pixel, d.left, d.bypass)
        : frameAt(d.pixel, d.left, viewport, width, seq.total);
    if (f !== d.last) {
      d.last = f;
      if (!d.handle) p.seek(f, true);
    }
  }
  function updateRange(
    anchor: number,
    px: number,
    left: number,
    bypass: boolean,
  ) {
    const { frame: f, snapped } = selectionEdge(
      px,
      left,
      viewport,
      width,
      seq.total,
      seq.joints,
      bypass,
      anchor,
    );
    setSnap(snapped ? f : null);
    if (review) {
      const side = drag.current?.handle;
      if (side === "start" || side === "end") return review.resize(side, f);
      return f;
    }
    p.setRange(
      f === anchor
        ? null
        : { start: Math.min(anchor, f), end: Math.max(anchor, f) },
    );
    return f;
  }
  function down(e: React.PointerEvent<HTMLDivElement>) {
    if (!e.isPrimary || e.button !== 0 || drag.current || grab.current) return;
    e.preventDefault();
    const rect = ruler.current!.getBoundingClientRect();
    const px = e.clientX - rect.left;
    ruler.current!.focus({ preventScroll: true });
    const handle = (e.target as Element).closest<HTMLElement>("[data-handle]")
      ?.dataset.handle;
    const region = (e.target as Element).closest<HTMLElement>("[data-proposal]")
      ?.dataset.proposal;
    if (
      review &&
      region !== undefined &&
      !handle &&
      Number(region) !== review.index
    ) {
      review.focus(Number(region));
      return;
    }
    const head = !handle && (e.target as Element).closest(".needle") !== null;
    const anchor = handle
      ? ((handle === "start" ? activeRange?.end : activeRange?.start) ?? frame)
      : review
        ? undefined
        : e.shiftKey
          ? frame
          : !head && e.clientY - rect.top >= 42
            ? selectionEdge(
                px,
                scroll,
                viewport,
                width,
                seq.total,
                seq.joints,
                e.altKey,
              ).frame
            : undefined;
    if (!handle && !review) p.setRange(null);
    const joint =
      !review && !head && e.clientY - rect.top > 33 ? jointAt(px) : undefined;
    const edge =
      (handle === "start" ? activeRange?.start : activeRange?.end) ?? frame;
    const offset = handle
      ? px - ((edge * width) / seq.total - scroll)
      : head
        ? px - (x - scroll)
        : 0;
    e.currentTarget.setPointerCapture(e.pointerId);
    setDragging(true);
    setHover(null);
    follow.current = true;
    drag.current = {
      id: e.pointerId,
      start: px,
      offset,
      pixel: px - offset,
      left: scroll,
      last: frame,
      at: performance.now(),
      joint: handle || e.shiftKey ? undefined : joint?.index,
      anchor,
      handle,
      bypass: e.altKey,
      moved: !handle && e.shiftKey,
    };
    if (handle) p.seek(frame);
    else if (head || joint) p.seek(frame, true);
    else {
      drag.current.last = frameAt(px, scroll, viewport, width, seq.total);
      p.seek(drag.current.last);
    }
  }
  function move(e: React.PointerEvent<HTMLDivElement>) {
    const d = drag.current;
    if (!d) {
      if ((e.target as Element).closest(".wing,.needle")) {
        setHover(null);
        return;
      }
      if (!grab.current) tooltip(e);
      return;
    }
    if (e.pointerId !== d.id) return;
    const px = e.clientX - ruler.current!.getBoundingClientRect().left;
    if (
      !d.moved &&
      (d.joint !== undefined || d.anchor !== undefined) &&
      Math.abs(px - d.start) < 3
    )
      return;
    d.bypass = e.altKey;
    d.moved = true;
    d.pixel = px - d.offset;
    if (!tick.current) tick.current = requestAnimationFrame(scrub);
  }
  function end(e: React.PointerEvent<HTMLDivElement>) {
    const d = drag.current;
    if (!d || e.pointerId !== d.id) return;
    cancelAnimationFrame(tick.current);
    tick.current = 0;
    if (e.type === "pointerup") {
      const px = e.clientX - ruler.current!.getBoundingClientRect().left;
      const moved = d.moved || Math.abs(px - d.start) >= 3;
      const f =
        d.anchor !== undefined && moved
          ? updateRange(d.anchor, px - d.offset, d.left, e.altKey)
          : frameAt(px - d.offset, d.left, viewport, width, seq.total);
      if (d.handle && review && moved)
        p.seek(clamp(f, review.bounds.start, review.bounds.end));
      else if (d.joint !== undefined && !moved) p.select(d.joint);
      else if (!d.handle) p.seek(f);
    } else if (!d.handle) p.seek(d.last);
    setSnap(null);
    drag.current = null;
    setDragging(false);
  }
  const legend = [
    ["已剪", seq.joints.length - seq.seams.length, "cutKey"],
    ["首尾", seq.edges, "edgeKey"],
    [
      "待复核",
      seq.markers.filter((m) => m.state === "待复核").length,
      "pendingKey",
    ],
    [
      "已保留",
      seq.markers.filter((m) => m.state === "已保留").length,
      "keptKey",
    ],
    ["手动", seq.markers.filter((m) => m.manual).length, "manualKey"],
    ["建议试听", seq.markers.filter((m) => m.listen).length, "listenKey"],
  ] as const;
  return (
    <section className="timeline" aria-busy={p.opening && !p.loadError}>
      {p.opening && (
        <div className="timeline-loading">
          {p.loadError ? (
            <div role="alert">
              {tr(p.loadError)}{" "}
              <button className="primary" onClick={p.retryOpen}>
                {tr("errorRetry")}
              </button>
            </div>
          ) : (
            <div role="status">
              <span>
                {tr(
                  !p.wave.length
                    ? "wave"
                    : !overview.complete
                      ? "loadingThumbs"
                      : "display",
                )}
              </span>
              <div
                className="cc-meter"
                role="progressbar"
                aria-label={tr("display")}
              >
                <i />
              </div>
            </div>
          )}
        </div>
      )}
      <div className="tools" inert={p.opening}>
        {review ? (
          <>
            <h2>{tr("时间线")}</h2>
            <span className="count">
              {review.index + 1} / {review.items.length}
            </span>
            <div className="grow" />
            <div className="draftActions">
              <button onClick={review.cancel}>
                {tr(review.autoCount ? "skipRest" : "cancelRange")}
              </button>
              <button
                className="primary"
                disabled={!review.count || p.locked}
                onClick={review.apply}
              >
                {tr("applyRange", { n: review.count })}
              </button>
            </div>
            <i />
          </>
        ) : (
          <>
            <h2>{tr("时间线")}</h2>
            <span className="count counts">
              <b>
                {seq.joints.length} {tr("个切点")}
              </b>{" "}
              · {seq.clips.length} {tr("个片段")}
              {seq.seams.length > 0
                ? tr(" · 含 ") +
                  seq.seams.length +
                  (p.linked ? tr(" 处原有切点") : tr(" 处素材接缝"))
                : ""}
            </span>
            <i />
            <button
              aria-label={tr("撤销")}
              title={tr("撤销") + " " + keys.undo}
              disabled={!p.undo}
              onClick={p.undo}
            >
              <Undo2 />
            </button>
            <button
              aria-label={tr("重做")}
              title={tr("重做") + " " + keys.redo}
              disabled={!p.redo}
              onClick={p.redo}
            >
              <Redo2 />
            </button>
            <div className="grow" />
            {p.range ? (
              <div className="selectionTools">
                <span>
                  <span>
                    {time(p.range.start, fps)} – {time(p.range.end, fps)} ·{" "}
                  </span>
                  {p.range.end - p.range.start} {tr("帧")}
                </span>
                <button
                  className="manual"
                  title={tr("剪去选区") + " " + keys.cut}
                  disabled={p.locked}
                  onClick={p.manual}
                >
                  {tr("剪去选区")}
                </button>
                <button
                  className="ai"
                  disabled={p.locked}
                  onClick={p.localReview}
                >
                  {tr("选区 AI 复核")}
                </button>
                <button
                  aria-label={tr("取消选区")}
                  title={tr("取消选区 Escape")}
                  onClick={() => p.setRange(null)}
                >
                  ×
                </button>
              </div>
            ) : (
              <div className="key">
                {legend
                  .filter(([, count]) => count > 0)
                  .map(([label, count, cls]) => (
                    <span key={cls} className={cls}>
                      {tr(label)} {count}
                    </span>
                  ))}
              </div>
            )}
          </>
        )}
        <button
          title={tr("缩小")}
          aria-label={tr("缩小")}
          disabled={level <= 0}
          onClick={() => change(level - 1)}
        >
          <Minus />
        </button>
        <input
          type="range"
          aria-label={tr("时间线缩放")}
          min="0"
          max={limit}
          step="any"
          value={level}
          onChange={(e) => change(+e.target.value)}
        />
        <button
          aria-label={tr("放大")}
          title={tr("放大")}
          disabled={level >= limit}
          onClick={() => change(level + 1)}
        >
          <Plus />
        </button>
        <i />
        <button
          className="fit"
          onClick={() => (review ? fitReview() : change(0))}
          title={tr(review ? "showSelection" : "显示整条时间线")}
        >
          <Maximize2 />
          {tr(review ? "showSelection" : "适应窗口")}
        </button>
      </div>
      <div className="lanes" inert={p.opening}>
        <div className="labels">
          <span className="markerLabel">{tr("复核项")}</span>
          <span>
            <Film />
            {tr("视频")}
          </span>
          <span>
            <AudioLines />
            <span title={tr(!p.wave.length ? "wave" : "人声")}>
              {tr(!p.wave.length ? "wavePending" : "人声")}
            </span>
          </span>
        </div>
        <div className="tracks" ref={tracks}>
          <div className="markerLane" aria-label={tr("全部复核项")}>
            {review
              ? layoutMarkers(
                  false,
                  {
                    ...seq,
                    seams: [],
                    markers: review.items.map((c, index) => ({
                      index,
                      point: (c.start + c.end) / 2,
                      kind: tr("rangeReview"),
                      listen: false,
                      longSpeech: false,
                      manual: false,
                      locked: false,
                      state: review.checked[index] ? "已剪" : "待复核",
                    })),
                  },
                  width,
                  scroll,
                  viewport,
                ).map((m) => (
                  <button
                    key={m.index}
                    style={{ left: m.x, top: m.row * 20 + 2 }}
                    data-state={m.state}
                    aria-pressed={review.index === m.index}
                    onClick={() => review.focus(m.index)}
                  >
                    {pad(m.index + 1)}
                  </button>
                ))
              : layoutMarkers(p.linked, seq, width, scroll, viewport).map(
                  (m) => (
                    <button
                      key={m.index}
                      style={{ left: m.x, top: m.row * 20 }}
                      data-state={m.state}
                      data-listen={m.listen || undefined}
                      data-manual={m.manual || undefined}
                      data-protected={m.locked || undefined}
                      data-priority={m.longSpeech || undefined}
                      aria-pressed={m.index === p.active}
                      title={m.label}
                      aria-label={m.label}
                      className={m.index < 0 ? "seam" : ""}
                      onClick={() =>
                        m.index < 0 ? p.seek(m.point) : p.select(m.index)
                      }
                    >
                      {m.locked && (
                        <LockKeyhole
                          className="marker-lock"
                          aria-hidden="true"
                        />
                      )}
                      {m.index < 0
                        ? p.linked
                          ? tr("原")
                          : tr("接")
                        : pad(m.index + 1)}
                    </button>
                  ),
                )}
          </div>
          <div
            id="timeline-view"
            className={"scrubber" + (dragging ? " dragging" : "")}
            onPointerDown={down}
            onPointerMove={move}
            onPointerUp={end}
            onPointerCancel={end}
            onLostPointerCapture={end}
            onDragStart={(e) => e.preventDefault()}
            onPointerLeave={() => setHover(null)}
          >
            <canvas
              ref={ruler}
              title={tr("拖动视频或波形选择片段，拖动标尺或红线定位")}
              aria-busy={p.opening}
              role="slider"
              tabIndex={0}
              aria-label={tr("成片播放头")}
              aria-valuemin={0}
              aria-valuemax={seq.total - 1}
              aria-valuenow={frame}
              aria-valuetext={time(frame, fps)}
            />
            {review && (
              <div className="draftRegions">
                {review.items.map((c, i) => (
                  <div
                    key={i}
                    className="draftRegion"
                    data-proposal={i}
                    data-active={i === review.index}
                    data-checked={review.checked[i]}
                    style={{
                      left: (c.start * width) / seq.total - scroll,
                      width: Math.max(
                        2,
                        ((c.end - c.start) * width) / seq.total,
                      ),
                    }}
                  />
                ))}
              </div>
            )}
            {!review && p.range && (
              <div
                className="rangeShade"
                style={{
                  left: (p.range.start * width) / seq.total - scroll,
                  width: ((p.range.end - p.range.start) * width) / seq.total,
                }}
              />
            )}
            {(["start", "end"] as const).map((side) => {
              const point = activeRange?.[side] ?? frame;
              const px = (point * width) / seq.total - scroll;
              if (px < -0.5 || px > viewport + 0.5) return null;
              const shift = side === "start" ? -1 : 1;
              // The visible tabs dock against the centre cap. Extend hit areas away
              // from the cap without changing the frame under the pointer.
              const clearance =
                Math.abs(px - headX) < 7 ? 7 - Math.abs(px - headX) : 0;
              const tab = clamp(
                px + (side === "start" ? -16 : 0) + shift * clearance,
                0,
                viewport - 16,
              );
              const docked = clearance > 0;
              const label = tr(
                side === "start" ? "拖动选区起点" : "拖动选区终点",
              );
              return (
                <div
                  key={side}
                  className="wing"
                  data-handle={side}
                  data-active={!!activeRange}
                  data-docked={docked}
                  data-snap={snap === point}
                  data-at={point}
                  title={
                    label +
                    " · " +
                    time(point, fps) +
                    " · " +
                    (mac ? "⌥" : "Alt") +
                    " " +
                    tr("暂时关闭吸附")
                  }
                  aria-label={label}
                  style={{ left: px }}
                >
                  <span style={{ left: tab - px }}>
                    <i />
                  </span>
                </div>
              );
            })}
            {headX >= -0.5 && headX <= viewport + 0.5 && (
              <div
                aria-hidden="true"
                className="needle"
                style={{ left: clamp(headX, 1, viewport - 1) }}
              >
                <svg width="14" height="18" viewBox="0 0 14 18">
                  <path
                    d="M2 1H12Q14 1 14 3V10.4Q14 11.5 13.1 12.2L7 17.5L.9 12.2Q0 11.5 0 10.4V3Q0 1 2 1Z"
                    fill="currentColor"
                  />
                </svg>
              </div>
            )}
          </div>
          {hover && (
            <span className="tip" style={{ left: hover.x }}>
              {hover.label}
            </span>
          )}
          {bar.max > 0 && (
            <div
              className="pan"
              role="scrollbar"
              aria-label={tr("时间线水平滚动条")}
              aria-controls="timeline-view"
              aria-orientation="horizontal"
              tabIndex={0}
              aria-valuemin={0}
              aria-valuemax={Math.round(bar.max)}
              aria-valuenow={Math.round(scroll)}
              onKeyDown={(e) => {
                const values: Record<string, number> = {
                  ArrowLeft: scroll - 40,
                  ArrowRight: scroll + 40,
                  PageUp: scroll - viewport * 0.9,
                  PageDown: scroll + viewport * 0.9,
                  Home: 0,
                  End: bar.max,
                };
                if (Object.hasOwn(values, e.key)) {
                  e.stopPropagation();
                  e.preventDefault();
                  panTo(values[e.key]);
                }
              }}
              onPointerDown={(e) => {
                if (
                  !e.isPrimary ||
                  e.button !== 0 ||
                  drag.current ||
                  grab.current
                )
                  return;
                e.preventDefault();
                const track = e.currentTarget;
                const px = e.clientX - track.getBoundingClientRect().left;
                const onThumb =
                  px >= bar.offset && px <= bar.offset + bar.thumb;
                const offset = onThumb ? px - bar.offset : bar.thumb / 2;
                grab.current = { id: e.pointerId, offset };
                track.setPointerCapture(e.pointerId);
                track.focus({ preventScroll: true });
                panTo(bar.position(px - offset));
              }}
              onPointerMove={(e) => {
                if (grab.current?.id === e.pointerId)
                  panTo(
                    bar.position(
                      e.clientX -
                        e.currentTarget.getBoundingClientRect().left -
                        grab.current.offset,
                    ),
                  );
              }}
              onLostPointerCapture={() => {
                grab.current = null;
              }}
            >
              <div
                className="panThumb"
                style={{
                  width: bar.thumb,
                  transform: "translateX(" + bar.offset + "px)",
                }}
              />
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
