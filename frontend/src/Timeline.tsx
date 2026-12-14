import { txt as tr } from "./i18n";
import { keys } from "./platform";
import { useTranslation } from "react-i18next";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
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
import { frameAt, scrollGeometry, zoomLeft } from "./viewport";
import { clamp, pad, time, type Sequence } from "./model";
import type { Range } from "./editing";
type Props = {
  linked: boolean;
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
  strip: HTMLImageElement | null,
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
  const ruler = 34,
    gap = 6,
    video = Math.floor((h - ruler - gap) * 0.54),
    audioY = ruler + video + gap,
    ah = h - audioY;
  const step =
    [
      1, 2, 5, 10, 15, 30, 60, 150, 300, 450, 900, 1800, 3600, 5400, 9000,
      18000,
    ].find((n) => n * scale >= 86) ?? 36000;
  const minor = step % 5 === 0 ? step / 5 : step % 2 === 0 ? step / 2 : 1;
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
    g.fillRect(x, 34 - (big ? 10 : 5), 1, big ? 10 : 5);
    if (big && x >= 0 && x < w - (step < fps ? 62 : 36)) {
      g.fillStyle = dark ? "#c2c8d2" : "#626c7b";
      g.fillText(time(f, fps, step < fps), x + 2, 11);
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
    if (strip?.naturalWidth) {
      for (let k = Math.floor((x0 - x) / tile); x + k * tile < x1; k++) {
        const sx = x + k * tile;
        const raw = Math.min(
          c.to - 1,
          c.from + (sx - x + Math.min(tile, end - sx) / 2) / scale,
        );
        const n = Math.max(0, Math.floor(raw / fps / 4));
        g.drawImage(
          strip,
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
    const mid = audioY + ah / 2;
    for (let px = Math.floor(x0); px < x1; px++) {
      const off = (px - x) / scale;
      const a = Math.max(
        0,
        Math.floor(((c.from + Math.max(off, 0)) / fps) * 100),
      );
      const b = Math.min(
        wave.length,
        Math.ceil((Math.min(c.to, c.from + off + 1 / scale) / fps) * 100),
      );
      let sum = 0,
        count = 0;
      for (let j = a; j < b; j++) {
        sum += Math.pow(10, (wave[j] + 15) / 18);
        count++;
      }
      let amp =
        clamp(Math.sqrt(sum / Math.max(count, 1)), 0.02, 1) * (ah * 0.46);
      g.fillRect(px, mid - amp, 1, Math.max(1, amp * 2));
    }
    g.strokeStyle = dark ? "#536273" : "#b7c6d8";
    g.lineWidth = 1;
    g.strokeRect(x + 0.5, ruler + 0.5, cw - 1, video - 1);
  });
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
  const [zoom, setZoom] = useState(0);
  const [left, setLeft] = useState(0);
  const [strip, setStrip] = useState<HTMLImageElement | null>(null);
  const [hover, setHover] = useState<{ x: number; label: string } | null>(null);
  const { seq, fps, frame, playing } = p;
  const width = viewport * 2 ** zoom;
  const scroll = clamp(left, 0, width - viewport);
  const x = (frame * width) / seq.total;
  const bar = scrollGeometry(viewport, width, scroll);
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
    moved: boolean;
  } | null>(null);
  const tick = useRef(0);
  const follow = useRef(true);
  const lastActive = useRef(p.active);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    const img = new Image();
    img.onload = () => setStrip(img);
    img.src = "/" + p.job + "/strip";
    return () => {
      img.onload = null;
    };
  }, [p.job]);
  useLayoutEffect(() => {
    const canvas = ruler.current!;
    const obs = new ResizeObserver(() => {
      setViewport(Math.max(1, canvas.clientWidth));
      setHeight(canvas.clientHeight);
    });
    obs.observe(canvas);
    return () => obs.disconnect();
  }, []);
  const oldSize = useRef(viewport);
  useLayoutEffect(() => {
    if (oldSize.current !== viewport) {
      const previous = oldSize.current;
      setLeft((v) => (v * viewport) / previous);
      oldSize.current = viewport;
    }
  }, [viewport]);
  function change(z: number) {
    if (drag.current || grab.current) return;
    const next = clamp(z, 0, 8);
    setLeft(zoomLeft(scroll, viewport, width, viewport * 2 ** next, x));
    setHover(null);
    setZoom(next);
  }
  useEffect(() => {
    if (p.fitKey) change(0);
  }, [p.fitKey]);
  function panTo(value: number) {
    follow.current = false;
    setHover(null);
    setLeft(clamp(value, 0, bar.max));
  }
  useLayoutEffect(() => {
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
  }, [frame, playing, p.active, seq]);
  useLayoutEffect(() => {
    paint(ruler.current!, p, strip, width, scroll);
  }, [
    strip,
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
        change(zoom + (e.deltaY < 0 ? 0.25 : -0.25));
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
  }, [zoom, viewport, scroll, x]);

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
      joint && e.clientY - rect.top > 23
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
    const f = frameAt(d.pixel, d.left, viewport, width, seq.total);
    if (f !== d.last) {
      if (d.anchor !== undefined && d.moved)
        updateRange(d.anchor, d.pixel, d.left);
      d.last = f;
      p.seek(f, true);
    }
  }
  function updateRange(anchor: number, px: number, left: number) {
    const f = clamp(
      Math.round(((left + clamp(px, 0, viewport)) * seq.total) / width),
      0,
      seq.total,
    );
    p.setRange(
      f === anchor
        ? null
        : { start: Math.min(anchor, f), end: Math.max(anchor, f) },
    );
  }
  function down(e: React.PointerEvent<HTMLDivElement>) {
    if (!e.isPrimary || e.button !== 0 || drag.current || grab.current) return;
    e.preventDefault();
    const rect = ruler.current!.getBoundingClientRect();
    const px = e.clientX - rect.left;
    ruler.current!.focus({ preventScroll: true });
    const handle = (e.target as Element).closest<HTMLElement>("[data-handle]")
      ?.dataset.handle;
    const head = !handle && (e.target as Element).closest(".needle") !== null;
    const anchor =
      handle && p.range
        ? handle === "start"
          ? p.range.end
          : p.range.start
        : e.shiftKey
          ? frame
          : !head && e.clientY - rect.top >= 34
            ? frameAt(px, scroll, viewport, width, seq.total)
            : undefined;
    if (!handle) p.setRange(null);
    const joint = !head && e.clientY - rect.top > 23 ? jointAt(px) : undefined;
    const offset = head ? px - (x - scroll) : 0;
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
      moved: !!handle || e.shiftKey,
    };
    if (head || joint) p.seek(frame, true);
    else {
      drag.current.last = frameAt(px, scroll, viewport, width, seq.total);
      p.seek(drag.current.last);
    }
  }
  function move(e: React.PointerEvent<HTMLDivElement>) {
    const d = drag.current;
    if (!d) {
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
      if (d.anchor !== undefined && (d.moved || Math.abs(px - d.start) >= 3))
        updateRange(d.anchor, px, d.left);
      if (d.joint !== undefined && !d.moved && Math.abs(px - d.start) < 3)
        p.select(d.joint);
      else p.seek(frameAt(px - d.offset, d.left, viewport, width, seq.total));
    } else {
      p.seek(d.last);
    }
    drag.current = null;
    setDragging(false);
  }
  return (
    <section className="timeline">
      <div className="tools">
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
              {time(p.range.start, fps)} – {time(p.range.end, fps)} ·{" "}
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
            <button className="ai" disabled={p.locked} onClick={p.localReview}>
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
            <span>
              {tr("已剪")} {seq.joints.length - seq.seams.length}
            </span>
            <span>
              {tr("首尾")} {seq.edges}
            </span>
            <span>
              {tr("待复核")}{" "}
              {seq.markers.filter((m) => m.state === "待复核").length}
            </span>
            <span>
              {tr("已保留")}{" "}
              {seq.markers.filter((m) => m.state === "已保留").length}
            </span>
            {seq.markers.some((m) => m.manual) && (
              <span className="manualKey">
                {tr("手动")} {seq.markers.filter((m) => m.manual).length}
              </span>
            )}
            {seq.markers.some((m) => m.listen) && (
              <span className="listenKey">
                {tr("建议试听")} {seq.markers.filter((m) => m.listen).length}
              </span>
            )}
          </div>
        )}
        <button
          title={tr("缩小")}
          aria-label={tr("缩小")}
          disabled={zoom <= 0}
          onClick={() => change(zoom - 1)}
        >
          <Minus />
        </button>
        <input
          type="range"
          aria-label={tr("时间线缩放")}
          min="0"
          max="8"
          step=".1"
          value={zoom}
          onChange={(e) => change(+e.target.value)}
        />
        <button
          aria-label={tr("放大")}
          title={tr("放大")}
          disabled={zoom >= 8}
          onClick={() => change(zoom + 1)}
        >
          <Plus />
        </button>
        <i />
        <button
          className="fit"
          onClick={() => change(0)}
          title={tr("显示整条时间线")}
        >
          <Maximize2 />
          {tr("适应窗口")}
        </button>
      </div>
      <div className="lanes">
        <div className="labels">
          <span className="markerLabel">{tr("复核项")}</span>
          <span>
            <Film />
            {tr("视频")}
          </span>
          <span>
            <AudioLines />
            {tr("人声")}
          </span>
        </div>
        <div className="tracks" ref={tracks}>
          <div className="markerLane" aria-label={tr("全部复核项")}>
            {layoutMarkers(p.linked, seq, width, scroll, viewport).map((m) => (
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
                  <LockKeyhole className="marker-lock" aria-hidden="true" />
                )}
                {m.index < 0
                  ? p.linked
                    ? tr("原")
                    : tr("接")
                  : pad(m.index + 1)}
              </button>
            ))}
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
              role="slider"
              tabIndex={0}
              aria-label={tr("成片播放头")}
              aria-valuemin={0}
              aria-valuemax={seq.total - 1}
              aria-valuenow={frame}
              aria-valuetext={time(frame, fps)}
            />
            {p.range && (
              <div className="rangeMask">
                <div
                  className="rangeShade"
                  style={{
                    left: (p.range.start * width) / seq.total - scroll,
                    width: ((p.range.end - p.range.start) * width) / seq.total,
                  }}
                >
                  <div data-handle="start" title={tr("拖动选区起点")} />
                  <div data-handle="end" title={tr("拖动选区终点")} />
                </div>
              </div>
            )}
            {x - scroll >= -width / (2 * seq.total) &&
              x - scroll <= viewport + width / (2 * seq.total) && (
                <div
                  aria-hidden="true"
                  className="needle"
                  style={{ left: clamp(x - scroll, 1, viewport - 1) }}
                />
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
