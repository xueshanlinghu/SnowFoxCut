export type Cut = {
  start: number;
  end: number;
  kind: string;
  editId?: string;
  selectionRun?: string;
  remainderOf?: string;
  locked?: boolean;
  created?: number;
  covered?: Cut[];
  text: string;
  after: string;
  note?: string;
  agent?: string;
  listen?: boolean;
  origin?: string;
  enabled: boolean;
  review: boolean;
  clicks: number;
};
export const isLocked = (c: Cut) => c.locked ?? !!c.editId;
export type Clip = {
  from: number;
  to: number;
  at: number;
  length: number;
  index: number;
};
export type Row = { text: string; start: number; end: number; window: number };
export type Disk = {
  linked: boolean;
  name: string;
  path?: string;
  backup?: string;
  dirty: boolean;
  error?: string;
  clips?: number;
  sources?: number;
};
export type Data = {
  mediaCount?: number;
  pointers?: import("./recording.ts").PointerData[] | null;
  pointer?: import("./recording.ts").PointerData | null;
  disk: Disk;
  selectionTypes: string[];
  plan: {
    name: string;
    frames: number;
    boundaries?: number[];
    recordingMap?: import("./recording.ts").RecordingMap;
    fps: number;
    cuts: Cut[];
    revision: number;
  };
  initial: Cut[];
  rows: Row[];
  wave: number[];
  rendered: Cut[] | null;
};
export type Job = { id: string; name: string; linked?: boolean; path?: string };
export const clamp = (x: number, a: number, b: number) =>
  Math.max(a, Math.min(x, b));
export const pad = (n: number) => String(n).padStart(2, "0");
export function time(f: number, fps: number, frames = true) {
  const t = Math.max(0, Math.floor(f)),
    s = Math.floor(t / fps);
  return (
    pad(Math.floor(s / 60)) +
    ":" +
    pad(s % 60) +
    (frames ? ":" + pad(t % fps) : "")
  );
}
export function compose(
  cuts: (Cut & { longSpeech?: boolean })[],
  frames: number,
  boundaries: number[] = [],
) {
  const clips: Clip[] = [],
    points: number[] = [];
  // Keep a physical source seam only if the source change is inside retained time.
  // A deletion spanning it already contributes exactly one join.
  function append(from: number, to: number, at: number, index: number) {
    let start = from;
    for (const seam of boundaries) {
      if (seam <= start || seam >= to) continue;
      clips.push({
        from: start,
        to: seam,
        at: at + start - from,
        length: seam - start,
        index: -1,
      });
      start = seam;
    }
    if (to > start)
      clips.push({
        from: start,
        to,
        at: at + start - from,
        length: to - start,
        index,
      });
  }
  let from = 0,
    at = 0;
  cuts.forEach(({ start, end, enabled }, index) => {
    points.push(at + start - from);
    if (!enabled) return;
    append(from, start, at, index);
    at += start - from;
    from = end;
  });
  append(from, frames, at, -1);
  const total = at + frames - from;
  if (!clips.length) throw new Error("至少保留一帧");
  const clipAt = (f: number) =>
    clips.find((c) => f < c.at + c.length) ?? clips[clips.length - 1];
  function source(f: number) {
    const c = clipAt(f);
    return clamp(f - c.at + c.from, 0, frames);
  }
  function output(raw: number) {
    for (const c of clips)
      if (raw < c.to) return c.at + Math.max(0, raw - c.from);
    return total;
  }
  const markers = cuts.map((c, index) => ({
    index,
    point: points[index],
    kind: c.kind,
    listen: !!c.listen,
    longSpeech: !!c.longSpeech,
    locked: isLocked(c),
    manual: c.origin === "手动" || (!c.origin && c.kind === "手动剪切"),
    state: c.review
      ? "待复核"
      : !c.enabled
        ? "已保留"
        : c.start === 0 || c.end === frames
          ? "首尾裁剪"
          : "已剪",
  }));
  const joints = clips
    .slice(0, -1)
    .map((c) => ({ point: c.at + c.length, index: c.index }));
  const seams = joints.filter((c) => c.index === -1);
  const edges = markers.filter((c) => c.state === "首尾裁剪").length;
  return {
    clips,
    points,
    total,
    clipAt,
    source,
    output,
    markers,
    joints,
    seams,
    edges,
  };
}
export type Sequence = ReturnType<typeof compose>;
export const signature = (cuts: Cut[]) =>
  JSON.stringify(cuts.filter((c) => c.enabled).map((c) => [c.start, c.end]));
export async function request<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(
    path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  if (!r.ok)
    throw Error(
      (await r.json().catch(() => null))?.error || "连接失败，请检查工作台服务",
    );
  return r.json();
}
