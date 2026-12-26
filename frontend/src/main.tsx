import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Sparkles,
  LockKeyhole,
  LockKeyholeOpen,
  Rewind,
  FastForward,
  Headphones,
  TriangleAlert,
  ChevronLeft,
  ChevronRight,
  Expand,
  LoaderCircle,
  Pause,
  Play,
  RotateCcw,
  Scissors,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
  X,
  StepBack,
  StepForward,
  Undo2,
} from "lucide-react";
import {
  isLocked,
  clamp,
  compose,
  pad,
  request,
  signature,
  time,
  type Cut,
  type Data,
  type Job,
} from "./model.ts";
import {
  nextRate,
  upcoming,
  matches,
  insertEdits,
  removeEdit,
  originalRange,
  type Range,
} from "./editing.ts";
import { playbackSpans, setPlaybackSpeed, spliceAudio } from "./playback.ts";
import { SettingsProvider, useTiming } from "./settings";
import { playlist } from "./audition";
import { PlaylistControls } from "./PlaylistControls";
import { speechIndex, listeningCues } from "./listening.ts";
import { DraftPanel, type Listen } from "./DraftPanel";
import {
  draftPreview,
  resizeDraft,
  type ReviewRequest,
  type Draft,
  type ReviewTrack,
  type Preview,
} from "./selectionReview";
import "./selectionReview.css";
import { SelectionDialog } from "./SelectionDialog";
import { mediaBase, recordingPosition } from "./recording.ts";
import { useRecording } from "./useRecording";
import { RecordingPointer } from "./RecordingPointer";
import { Timeline } from "./Timeline.tsx";
import { Review } from "./Review";
import "./style.css";
import "./toolbar.css";
import "./reviewTools.css";
import { useTranslation } from "react-i18next";
import { txt as t, errorText } from "./i18n";
import { keys } from "./platform";
import { AutoEditDialog } from "./AutoEditDialog";
import { Toolbar } from "./Toolbar";
import { useTasks, type TaskController } from "./useTasks";
import { openingTarget } from "./overview";
import { useProject } from "./useProject";

const path = "/";
function App() {
  const [jobs, setJobs] = useState<Job[]>([]),
    [data, setData] = useState<Data>(),
    [job, setJob] = useState(""),
    [issue, setIssue] = useState("");
  const [notice, setNotice] = useState("");
  const { i18n } = useTranslation();
  const requestId = useRef(0);
  const [opening, setOpening] = useState(false);
  const [session, setSession] = useState(0);
  const [openingError, setOpeningError] = useState("");
  const [openingId, setOpeningId] = useState("");
  const [opened, setOpened] = useState<import("./useTasks").Task>();
  const started = useRef(0);
  async function loadJob(id: string, message = "", switching = false) {
    const stamp = ++requestId.current;
    started.current = performance.now();
    setOpened(undefined);
    setOpeningId(id);
    setOpeningError("");
    setOpening(true);
    try {
      const latest = await request<Data>("/" + id + "/data");
      if (stamp !== requestId.current) return;
      if (switching) {
        window.history.replaceState({}, "", "/?job=" + id);
        void request<Job[]>("/jobs")
          .then((items) => {
            if (stamp === requestId.current) setJobs(items);
          })
          .catch(() => {});
      }
      setIssue("");
      setSession(stamp);
      setJob(id);
      setData(latest);
      setNotice(message);
    } catch (e) {
      if (stamp === requestId.current) {
        setOpening(false);
        setOpeningError(errorText(e));
        setIssue(errorText(e));
      }
    }
  }
  const refresh = (message: string) => loadJob(job, message);
  const switchJob = (id: string) => void loadJob(id, "", true);
  const worker = useTasks((q) => {
    if (q.kind === "open" && q.job) {
      switchJob(q.job);
    }
    if (q.kind === "edit" && q.job === job)
      void refresh(q.disk?.error ? errorText(q.disk.error) : t("finished"));
  });
  const retryOpen = () => void loadJob(openingId, "", true);
  const pendingOpen = (opening || !!openingError) && !worker.busy;
  const tasks: TaskController = pendingOpen
    ? {
        ...worker,
        task: {
          kind: "open",
          id: "display-" + requestId.current,
          job: openingId,
          state: openingError ? "failed" : "running",
          step: "display",
          elapsed: (performance.now() - started.current) / 1000,
          name: jobs.find((j) => j.id === openingId)?.name,
          percent: null,
          cancellable: false,
          error: openingError || undefined,
        },
        busy: opening,
        retry: retryOpen,
      }
    : opened &&
        !worker.busy &&
        (!worker.task ||
          (worker.task.kind === "open" && worker.task.state === "done"))
      ? { ...worker, task: opened }
      : worker;
  const [theme, setTheme] = useState(localStorage.getItem("theme") || "light");
  const [systemDark, setSystem] = useState(
    matchMedia("(prefers-color-scheme: dark)").matches,
  );
  const dark = theme === "dark" || (theme === "system" && systemDark);
  useEffect(() => {
    const media = matchMedia("(prefers-color-scheme: dark)");
    const update = () => setSystem(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.documentElement.lang = i18n.language;
    localStorage.setItem("theme", theme);
    document.title = (data ? data.plan.name + " · " : "") + "SnowFoxCut";
  }, [dark, theme, data, i18n.language]);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    (async () => {
      const requested = new URLSearchParams(location.search).get("job");
      const list = request<Job[]>("/jobs");
      if (requested && /^[a-f0-9]{16}$/.test(requested) && !requestId.current) {
        void loadJob(requested);
      }
      const all = await list;
      setJobs(all);
      const id =
        all.find(
          (j) => j.id === new URLSearchParams(location.search).get("job"),
        )?.id ?? all[0]?.id;
      if (!id) return;
      if (
        !requestId.current ||
        (requested && requested !== id && requestId.current === 1)
      )
        await loadJob(id);
    })()
      .catch((e) => setIssue(errorText(e)))
      .finally(() => setLoaded(true));
  }, []);
  useEffect(() => {
    if (!loaded || issue || !new URLSearchParams(location.search).has("open"))
      return;
    window.history.replaceState({}, "", job ? "/?job=" + job : "/");
    void tasks.submit("/open", {});
  }, [loaded]);
  if (!data)
    return (
      <>
        <Toolbar
          {...{ job, jobs, switchJob, theme, setTheme, tasks }}
          pause={() => {}}
          duration={0}
          pending={0}
          commands={{}}
        />
        <div className="cc-empty">
          <h2>{issue || (loaded ? t("noProject") : t("正在加载工程…"))}</h2>
          {loaded && (
            <button
              className="primary"
              disabled={tasks.busy}
              onClick={() => tasks.submit("/open", {})}
            >
              {t("open")}
            </button>
          )}
        </div>
      </>
    );
  return (
    <Editor
      key={job + ":" + session}
      opening={opening && (session === requestId.current || openingId === job)}
      loadError={openingId === job ? openingError : ""}
      rendered={() => {
        if (session === requestId.current) {
          setOpening(false);
          // Record successful previews, including switches that make no edits.
          if (!data.disk.error)
            void request("/" + job + "/visited", {}).catch(() => {});
          setOpened({
            id: "visible-" + session,
            kind: "open",
            job,
            name: data.plan.name,
            state: "done",
            step: "display",
            percent: 100,
            elapsed: (performance.now() - started.current) / 1000,
            cancellable: false,
          });
          worker.show(false);
        }
      }}
      failed={(msg) => {
        if (session === requestId.current) {
          setOpeningError(msg);
          setOpening(false);
        }
      }}
      retryOpen={retryOpen}
      {...{ job, jobs, switchJob, data, dark, refresh, notice }}
      {...{ tasks, theme, setTheme }}
    />
  );
}
type Props = {
  opening: boolean;
  loadError: string;
  rendered: () => void;
  failed: (msg: string) => void;
  retryOpen: () => void;
  job: string;
  jobs: Job[];
  switchJob: (id: string) => void;
  data: Data;
  dark: boolean;
  tasks: TaskController;
  theme: string;
  setTheme: (s: string) => void;
  refresh: (message: string) => Promise<void>;
  notice: string;
};
type Mode = "成片" | "原录" | "选区" | "剪后试听";
function Editor({
  opening,
  loadError,
  rendered,
  failed,
  retryOpen,
  data,
  job,
  jobs,
  switchJob,
  dark,
  tasks,
  theme,
  setTheme,
  refresh,
  notice,
}: Props) {
  useTranslation();
  const url = path + job + "/",
    { plan, rows } = data,
    { fps, frames } = plan;
  const [jumpTo] = useState(() =>
    openingTarget(
      new URLSearchParams(location.search).get("cut"),
      plan.cuts.length,
    ),
  );
  const initialized = useRef(false);
  const [cuts, setCuts] = useState(plan.cuts),
    [active, setActive] = useState(jumpTo ?? 0);
  const [filter, setFilter] = useState("全部"),
    [mode, setMode] = useState<Mode>("成片");
  const [running, setRunning] = useState(false),
    [frame, setFrame] = useState(0),
    [speed, setSpeed] = useState(1),
    [muted, setMuted] = useState(false);
  const [error, setError] = useState(data.disk.error || "");
  const [firstPicture, setFirstPicture] = useState(false);
  const [painted, setPainted] = useState(false);
  const [loadFailure, setLoadFailure] = useState("");
  const waiting = opening || !!loadError;
  useEffect(() => {
    if (!opening) return;
    if (loadFailure) {
      failed(loadFailure);
      return;
    }
    if (!painted) return;
    let id = requestAnimationFrame(() => {
      id = requestAnimationFrame(rendered);
    });
    return () => cancelAnimationFrame(id);
  }, [opening, painted, loadFailure]);
  useEffect(() => {
    if (!opening || painted) return;
    const timer = window.setTimeout(
      () => setLoadFailure("displayTimeout"),
      60000,
    );
    return () => window.clearTimeout(timer);
  }, [opening, painted]);
  function pictureReady(el: HTMLVideoElement) {
    if (el === video.current && !el.seeking && el.readyState >= 2)
      setFirstPicture(true);
  }
  const [wave, setWave] = useState(data.wave);
  const [sprite, setSprite] = useState(false);
  const [pointers, setPointers] = useState(data.pointers);
  useEffect(() => {
    if (!data.mediaCount) return;
    const abort = new AbortController();
    async function load<T>(name: string, done: (value: T) => void) {
      try {
        const response = await fetch(url + name, { signal: abort.signal });
        if (!response.ok) throw Error((await response.json()).error);
        const value = await response.json();
        if (
          name === "pointers" &&
          (!Array.isArray(value) || value.length !== data.mediaCount)
        )
          throw Error("pointerError");
        if (name === "wave" && (!Array.isArray(value) || !value.length))
          throw Error("waveError");
        if (!abort.signal.aborted) done(value);
      } catch (e) {
        if (!abort.signal.aborted) setLoadFailure(errorText(e));
      }
    }
    void load<number[]>("wave", setWave);
    void load<NonNullable<Data["pointers"]>>("pointers", setPointers);
    return () => abort.abort();
  }, [url, data]);
  const project = useProject(job, data, setError);
  const { rev, queue, failure, persist } = project;
  const reviewing =
    tasks.busy &&
    tasks.task?.kind !== "render" &&
    tasks.task?.kind !== "download";
  const busy = tasks.busy;
  const [showReview, setShowReview] = useState(false);
  const [confirmation, setConfirmation] = useState<"start" | "review" | null>(
    null,
  );
  const [sidebar, setSidebar] = useState(true);
  const [fit, setFit] = useState(0);
  const [banner, setBanner] = useState(notice);
  useEffect(() => {
    if (!banner) return;
    const t = window.setTimeout(() => setBanner(""), 4500);
    return () => window.clearTimeout(t);
  }, [banner]);
  const [loading, setLoading] = useState(false);
  const undo = useRef<Cut[][]>([]),
    redo = useRef<Cut[][]>([]);
  const { priority: longSpeechSeconds, audition } = useTiming();
  const isLong = useMemo(
    () => speechIndex(rows, wave, fps, longSpeechSeconds),
    [rows, wave, fps, longSpeechSeconds],
  );
  // Presentation only. Never persist suggested listening flags in the edit plan.
  const cues = useMemo(() => listeningCues(cuts, isLong), [cuts, isLong]);
  const seq = useMemo(
    () => compose(cues, frames, plan.boundaries),
    [cues, frames, plan.boundaries],
  );
  const list = useMemo(
    () => playlist(seq, cues, fps, audition),
    [seq, cues, fps, audition],
  );
  const [slot, setSlot] = useState<number | null>(null);
  const resume = useRef(0);
  const native =
    !!data.rendered && signature(data.rendered) === signature(cuts);
  const selected = cuts[active],
    cursor = useRef(0),
    activeRef = useRef<HTMLButtonElement>(null);
  const id = useRef(0),
    audio = useRef<HTMLAudioElement | null>(null),
    audioCache = useRef<{ key: string; url: string } | null>(null),
    buffer = useRef<Promise<ArrayBuffer> | null>(null);
  const mapping = plan.recordingMap;
  const mediaCount = data.mediaCount || data.pointers?.length || 1;
  const multi = mediaCount > 1;
  const mappedAudio = !!mapping && (mapping.length > 1 || mapping[0][1] !== 0);
  const player = useRecording(url, mapping, fps, multi);
  const { video, picture } = player;
  const track = pointers?.[picture.slot] ?? data.pointer;
  const pointer = track?.size ? track : null;
  useEffect(() => {
    if (!pointer || !opening) return;
    let alive = true;
    const img = new Image();
    img.src = mediaBase(url, picture.slot, multi) + "pointer";
    img
      .decode()
      .then(() => {
        if (alive) setSprite(true);
      })
      .catch(() => {
        if (alive) setLoadFailure("pointerError");
      });
    return () => {
      alive = false;
    };
  }, [pointer, url, picture.slot, multi, opening]);
  const mainSrc = url + (native ? "preview" : "video");
  const note = selected?.note?.replace(
    /^(删除成片选区 |Selected range )/,
    t("删除成片选区 "),
  );
  const pending = cuts.filter((c) => c.review).length;
  const listen = cues.filter((c) => c.listen).length;
  const highlights = cues.filter((c) => c.longSpeech).length;
  const priorityTitle = t("长口播提示", { seconds: longSpeechSeconds });
  const priority = cues[active]?.longSpeech;
  const retakes = cuts.filter((c) => matches(c, "重录")).length;
  const [draft, setDraft] = useState<Draft | null>(null);
  const originals = useRef<Cut[]>([]);
  const [listening, setListening] = useState<Listen | null>(null);
  const [range, setRange] = useState<Range | null>(null);
  const [dialog, setDialog] = useState<"history" | "range" | null>(null);
  const [processing, setProcessing] = useState(false);
  const localCuts = cuts
    .filter((c) => c.editId)
    .sort((a, b) => (b.created ?? 0) - (a.created ?? 0));
  const rate = useRef(0);
  const returnTo = useRef<number | null>(null);
  const visible = useMemo(
    () => cues.flatMap((c, i) => (matches(c, filter) ? [i] : [])),
    [cues, filter],
  );
  const positionInFilter = visible.indexOf(active);
  const previousCut = visible[positionInFilter - 1];
  const nextCut = visible[positionInFilter + 1];
  function changeFilter(nextFilter: string) {
    if (nextFilter === filter) return;
    const indices = cues.flatMap((c, i) => (matches(c, nextFilter) ? [i] : []));
    const index = upcoming(seq.points, indices, cursor.current);
    setFilter(nextFilter);
    if (index >= 0) select(index);
    else if (slot !== null) seek(cursor.current, false, false);
  }
  const scrollToItem = () =>
    requestAnimationFrame(() => {
      const item = activeRef.current,
        panel = item?.parentElement;
      if (!item || !panel) return;
      // Only scroll the review list. Selecting a cut must never move the timeline.
      const bounds = panel.getBoundingClientRect(),
        row = item.getBoundingClientRect();
      if (row.top < bounds.top) panel.scrollTop += row.top - bounds.top;
      else if (row.bottom > bounds.bottom)
        panel.scrollTop += row.bottom - bounds.bottom;
    });
  useEffect(() => {
    const panel = activeRef.current?.parentElement;
    if (!panel) return;
    const observer = new ResizeObserver(scrollToItem);
    observer.observe(panel);
    return () => observer.disconnect();
  }, [active, filter]);
  function halt() {
    setListening(null);
    setSlot(null);
    resume.current = 0;
    rate.current = 0;
    setSpeed(1);
    id.current++;
    video.current?.pause();
    if (audio.current) {
      audio.current.onended = null;
      audio.current.pause();
      audio.current.removeAttribute("src");
      audio.current.load();
      audio.current = null;
    }
    setRunning(false);
    setLoading(false);
  }
  function locate(f: number, src: string, raw: number) {
    player.locate(raw, src, rate.current, muted);
    cursor.current = f;
    setFrame(f);
  }
  function seek(f: number, scrubbing = false, track = true) {
    halt();
    setMode("成片");
    const t = clamp(Math.round(f), 0, seq.total - 1);
    if (track) {
      const next = upcoming(seq.points, visible, t);
      if (next >= 0) setActive(next);
    }
    // Don't cancel the decoder's pending seek on every pointer sample.
    // The playhead updates immediately. Release always seeks the exact final frame.
    if (
      scrubbing &&
      video.current?.seeking &&
      video.current.getAttribute("src") ===
        (multi
          ? mediaBase(
              url,
              recordingPosition(mapping, seq.source(t)).slot,
              true,
            ) + "video"
          : mainSrc)
    ) {
      cursor.current = t;
      setFrame(t);
      return;
    }
    locate(t, mainSrc, native ? t : seq.source(t));
  }
  function select(i: number) {
    setRange(null);
    setActive(i);
    seek(seq.points[i], false, false);
    scrollToItem();
  }
  useLayoutEffect(() => {
    if (!initialized.current) {
      initialized.current = true;
      seek(
        jumpTo === null ? 0 : (seq.points[jumpTo] ?? 0),
        false,
        jumpTo === null,
      );
      return;
    }
    const source = returnTo.current;
    returnTo.current = null;
    if (source !== null) seek(seq.output(source));
    else seek(seq.points[active] ?? 0, false, false);
  }, [cuts]);
  useEffect(() => {
    scrollToItem();
  }, [active]);
  useEffect(() => {
    if (!running || slot !== null || mode !== "成片") return;
    const i = upcoming(seq.points, visible, frame);
    if (i >= 0 && i !== active) setActive(i);
  }, [running, mode, frame, seq, visible, active, slot]);
  useEffect(() => {
    const surfaces = [player.primary.current, player.secondary.current];
    return () => {
      halt();
      for (const v of surfaces) {
        if (!v) continue;
        v.pause();
        v.removeAttribute("src");
        v.load();
      }
      if (audioCache.current) URL.revokeObjectURL(audioCache.current.url);
    };
  }, []);
  function shuttle(dir: -1 | 1) {
    if (slot !== null && dir === 1) {
      if (!running) {
        void start("成片", 1, resume.current);
        return;
      }
      const next = nextRate(rate.current, 1);
      rate.current = next;
      setSpeed(next);
      setPlaybackSpeed(video.current!, next);
      if (audio.current) setPlaybackSpeed(audio.current, next);
      return;
    }
    const requested = nextRate(mode === "成片" ? rate.current : 0, dir);
    if (rate.current === requested && mode === "成片") return;
    if (dir === 1 && rate.current > 0 && mode === "成片" && running) {
      rate.current = requested;
      setSpeed(requested);
      setPlaybackSpeed(video.current!, requested);
      if (audio.current) setPlaybackSpeed(audio.current, requested);
      return;
    }
    if (dir === 1) {
      void start("成片", requested);
      return;
    }
    if (rate.current < 0) {
      rate.current = requested;
      setSpeed(requested);
      return;
    }
    if (cursor.current === 0) {
      seek(0);
      return;
    }
    halt();
    const token = id.current;
    rate.current = requested;
    setSpeed(requested);
    setMode("成片");
    setRunning(true);
    locate(
      cursor.current,
      mainSrc,
      native ? cursor.current : seq.source(cursor.current),
    );
    // Chromium doesn't support negative video playbackRate. Drive the output clock
    // backwards, map to retained source frames and avoid queuing redundant seeks.
    let pos = cursor.current,
      previous = performance.now();
    function reverse(now: number) {
      if (token !== id.current) return;
      pos += (Math.max(0, now - previous) * rate.current * fps) / 1000;
      previous = now;
      if (pos <= 0) {
        seek(0);
        return;
      }
      const n = Math.floor(pos);
      if (n !== cursor.current) {
        cursor.current = n;
        setFrame(n);
      }
      player.follow(native ? n : seq.source(n), mainSrc, rate.current, () =>
        seek(n),
      );
      requestAnimationFrame(reverse);
    }
    requestAnimationFrame(reverse);
  }
  useEffect(() => {
    if (filter === "建议试听" && !listen) setFilter("全部");
  }, [filter, listen]);
  function auditionAll(offset = 0) {
    if (!list.total || offset < 0 || offset >= list.total) return;
    setSidebar(true);
    setFilter("建议试听");
    setRange(null);
    void start("成片", 1, offset);
  }
  function toggleAuditions() {
    if (slot === null) return auditionAll();
    if (!running && !loading) return auditionAll(resume.current);
    const at = Math.min(
      list.total - 1,
      Math.floor((audio.current?.currentTime ?? resume.current / fps) * fps),
    );
    halt();
    resume.current = at;
    setSlot(list.at(at)?.slot ?? slot);
  }
  function stopAuditions() {
    seek(seq.points[active] ?? cursor.current, false, false);
  }
  async function start(
    kind: Mode = "成片",
    requested?: number,
    playlistOffset?: number,
    preview?: Preview & { kind: Listen },
  ) {
    if (slot !== null && kind === "成片" && requested === undefined)
      return toggleAuditions();
    const continuous = playlistOffset !== undefined;
    if (
      requested === undefined &&
      (rate.current !== 0 || running || loading) &&
      kind === "成片"
    ) {
      seek(cursor.current);
      return;
    }
    halt();
    const playSpeed = requested ?? 1;
    rate.current = playSpeed;
    setSpeed(playSpeed);
    const token = id.current;
    if (preview) setListening(preview.kind);
    const local = kind !== "成片" || !!preview,
      isCut = kind === "剪后试听" || !!preview;
    const a = selected?.start ?? 0,
      b = selected?.end ?? 0;
    // A cut audition follows the same joins as normal playback. When auditioning
    // a restored cut, simulate applying just that cut without editing the project.
    const timeline =
      preview?.timeline ??
      (isCut && !selected.enabled
        ? compose(
            cuts.map((c, i) => (i === active ? { ...c, enabled: true } : c)),
            frames,
            plan.boundaries,
          )
        : seq);
    const rawPreview = local && !isCut;
    const first = preview
      ? preview.start
      : continuous
        ? playlistOffset
        : rawPreview
          ? kind === "选区"
            ? a
            : Math.max(0, a - Math.round(audition * fps))
          : isCut
            ? Math.max(0, timeline.points[active] - Math.round(audition * fps))
            : cursor.current >= seq.total - 1
              ? 0
              : cursor.current;
    const last = preview
      ? preview.end
      : continuous
        ? list.total
        : rawPreview
          ? kind === "选区"
            ? b
            : Math.min(frames, b + Math.round(audition * fps))
          : isCut
            ? Math.min(
                timeline.total,
                timeline.points[active] + Math.round(audition * fps),
              )
            : timeline.total;
    const splice =
      continuous || isCut || (!local && !native && cuts.some((c) => c.enabled));
    const useAudio = splice || mappedAudio;
    const map = (f: number) =>
      continuous
        ? (list.at(f)?.raw ?? frames)
        : splice
          ? timeline.source(f)
          : f;
    if (continuous) {
      const current = list.at(first)!;
      setSlot(current.slot);
      setActive(current.index);
      resume.current = first;
    }
    const firstOut = local || continuous ? seq.output(map(first)) : first;
    const playbackSrc = local || continuous ? url + "video" : mainSrc;
    locate(firstOut, playbackSrc, map(first));
    const v = video.current!;
    let warmed = -1;
    setMode(kind);
    let track: HTMLAudioElement | null = null;
    try {
      if (useAudio) {
        setLoading(true);
        v.muted = true;
        if (!splice) {
          // Let the media element use byte ranges instead of waiting for the entire WAV.
          track = new Audio(url + "audio");
        } else {
          buffer.current ??= fetch(url + "audio").then((r) => {
            if (!r.ok) throw Error("读取录音失败");
            return r.arrayBuffer();
          });
          const recording = await buffer.current;
          if (token !== id.current) return;
          // Reuse the complete cut track across seeks. A local audition is bounded
          // so its audio stops precisely even if the animation loop is throttled.
          const spans = continuous
            ? list.spans
            : playbackSpans(timeline, isCut ? first : 0, last);
          const key = JSON.stringify(spans);
          if (audioCache.current?.key !== key) {
            const blob = spliceAudio(recording, fps, spans);
            if (audioCache.current) URL.revokeObjectURL(audioCache.current.url);
            audioCache.current = { key, url: URL.createObjectURL(blob) };
          }
          track = new Audio(audioCache.current.url);
        }
        audio.current = track;
        track.muted = muted;
        setPlaybackSpeed(track, playSpeed);
        if (!isCut) track.currentTime = first / fps;
      }
      if (track) await Promise.all([v.play(), track.play()]);
      else await v.play();
      if (id.current !== token) return;
      setLoading(false);
      setRunning(true);
      const finish = () => {
        if (id.current !== token) return;
        if (continuous) {
          const final = list.clips.at(-1)!.index;
          setActive(final);
          seek(seq.points[final], false, false);
          setBanner(t("finishListening", { count: list.clips.length }));
          return;
        }
        seek(
          preview
            ? preview.returnFrame
            : local
              ? seq.points[active]
              : seq.total - 1,
          false,
          !local,
        );
      };
      if (track) track.onended = finish;
      function loop() {
        if (id.current !== token) return;
        // The edited audio clock already accounts for speed changes and seeks.
        const point =
          (isCut ? first : 0) +
          Math.floor((track ?? v).currentTime * fps + 0.001);
        if (point >= last || (track ?? v).ended) return finish();
        const step = continuous ? list.at(point) : null;
        if (step) {
          setSlot(step.slot);
          setActive(step.index);
          resume.current = point;
        }
        const raw = step?.raw ?? (splice ? map(point) : point);
        if (useAudio) {
          player.follow(raw, playbackSrc, rate.current, () => {
            if (id.current === token) {
              seek(cursor.current);
              setError("无法播放，请检查录音或刷新重试。");
            }
          });
          // Prime the exact entry after the next edit, including playlist skips.
          if (multi && mapping && point >= warmed) {
            const here = recordingPosition(mapping, raw).slot;
            const through = Math.min(
              last,
              point + Math.ceil(2 * fps * rate.current),
            );
            warmed = point + Math.max(1, Math.floor(fps / 4));
            for (let n = point + 1; n < through; n++) {
              const future = map(n);
              if (recordingPosition(mapping, future).slot !== here) {
                player.prime(future);
                warmed = n;
                break;
              }
            }
          }
        } else if (mapping) player.follow(raw, playbackSrc, 0, () => {});

        cursor.current = clamp(
          local || continuous ? seq.output(raw) : point,
          0,
          seq.total - 1,
        );
        setFrame(cursor.current);
        requestAnimationFrame(loop);
      }
      requestAnimationFrame(loop);
    } catch (e) {
      if (token === id.current) {
        buffer.current = null;
        seek(firstOut);
        setError("无法播放，请检查录音或刷新重试。");
      }
    }
  }
  function commit(
    next: Cut[],
    record = true,
    index = active,
    preserveRange = false,
  ) {
    if (waiting || reviewing) return;
    halt();
    if (next.some((c, i) => i > 0 && next[i - 1].end > c.start)) {
      returnTo.current = null;
      setError("恢复后与其他剪口重叠，请先撤回该处后添加的剪口。");
      return;
    }
    if (
      next.reduce((n, c) => n + (c.enabled ? c.end - c.start : 0), 0) >= frames
    ) {
      setError("至少保留一帧。");
      return;
    }
    if (preserveRange) returnTo.current = seq.source(cursor.current);
    else setRange(null);
    setActive(clamp(index, 0, Math.max(next.length - 1, 0)));
    if (record) {
      undo.current.push(cuts);
      redo.current = [];
    }
    if (
      filter === "建议试听" &&
      !next[index]?.listen &&
      (!next[index] || !isLong(next[index]))
    )
      setFilter("全部");
    setCuts(next);
    persist(next);
  }
  function addEdits(edits: Cut[], origin: string) {
    const stamp = Date.now();
    const created = edits.map((e) => ({
      ...e,
      editId: crypto.randomUUID(),
      locked: true,
      created: stamp,
      enabled: true,
      review: false,
      clicks: 0,
      origin,
    }));
    const next = insertEdits(
      cuts,
      created,
      origin === "手动" ? "manual" : "agent",
    );
    compose(next, frames);
    const idx = next.findIndex((c) => c.editId === created[0].editId);
    setFilter("全部");
    setDialog(null);
    commit(next, true, idx);
    setBanner(
      t("已剪去 {{n}} 处，{{key}} 可撤销", {
        n: created.length,
        key: keys.undo,
      }),
    );
  }
  function manualCut() {
    if (waiting || !range || processing || reviewing || busy || failure.current)
      return;
    try {
      const bounds = originalRange(seq, range);
      addEdits(
        [
          {
            ...bounds,
            kind: "手动剪切",
            text: "手动选区",
            after: "",
            note:
              "删除成片选区 " +
              time(range.start, fps) +
              " – " +
              time(range.end, fps),
            clicks: 0,
            review: false,
            enabled: true,
          },
        ],
        "手动",
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }
  function undoEdit(key: string) {
    const idx = cuts.findIndex((c) => c.editId === key);
    if (idx < 0) return;
    const next = removeEdit(cuts, key);
    returnTo.current = cuts[idx].start;
    setFilter("全部");
    setDialog(null);
    commit(next, true, idx);
    setBanner(t("已撤回新增剪口"));
  }
  async function submitRange(options: ReviewRequest) {
    if (!range) return;
    const bounds = originalRange(seq, range);
    const local =
      options.scope === "focus" &&
      options.groups.length === 1 &&
      options.groups[0] === "pause";
    setProcessing(true);
    try {
      await queue.current;
      if (failure.current) throw Error("请先保存工程");
      const r = await request<{
        edits: Cut[];
        summary: string;
        suggestions?: Cut[];
        pauseThreshold?: number;
        protected?: boolean;
      }>(url + "selection", { revision: rev.current, ...range, ...options });
      const direct = options.action === "cut";
      const origin = local ? "本地检测" : "选区 AI";
      const items = [
        ...(direct ? [] : r.edits.map((c) => ({ ...c, enabled: true }))),
        ...(r.suggestions ?? []).map((c) => ({ ...c, enabled: false })),
      ].sort((a, b) => a.start - b.start);
      if (!items.length && !r.edits.length) {
        if (local)
          throw Error(
            t(r.protected ? "protectedSelection" : "noLongPause", {
              seconds: r.pauseThreshold ?? 0,
            }),
          );
        throw Error(
          t("选区未改动。未确认问题或没有合适的剪切边界。") + r.summary,
        );
      }
      if (direct && r.edits.length) addEdits(r.edits, origin);
      if (!items.length) return;
      halt();
      setDialog(null);
      setRange(null);
      setBanner("");
      originals.current = items;
      setDraft({
        bounds,
        origin,
        items,
        index: 0,
        autoCount: direct ? r.edits.length : 0,
      });
      if (direct && r.edits.length) returnTo.current = items[0].start;
      else seek(seq.output(items[0].start), false, false);
    } finally {
      setProcessing(false);
    }
  }
  function focusDraft(index: number) {
    if (!draft) return;
    setDraft({ ...draft, index });
    seek(seq.output(draft.items[index].start), false, false);
  }
  function resize(side: keyof Range, raw: number) {
    if (!draft) return cursor.current;
    const next = resizeDraft(draft, cuts, seq, side, raw);
    setDraft(next);
    const edge = seq.output(next.items[next.index][side]);
    seek(edge, true, false);
    return edge;
  }
  function listenDraft(kind: Listen) {
    if (!draft) return;
    if (listening === kind) {
      seek(cursor.current, false, false);
      return;
    }
    try {
      const trial = draftPreview(
        draft,
        cuts,
        frames,
        seq,
        Math.round(audition * fps),
        kind,
      );
      void start(
        kind === "before" ? "原录" : kind === "only" ? "选区" : "剪后试听",
        1,
        undefined,
        { ...trial, kind },
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const current = draft?.items[draft.index];
  const trackReview: ReviewTrack | undefined = draft
    ? {
        items: draft.items.map((c) => ({
          start: seq.output(c.start),
          end: seq.output(c.end),
        })),
        checked: draft.items.map((c) => c.enabled),
        bounds: {
          start: seq.output(draft.bounds.start),
          end: seq.output(draft.bounds.end),
        },
        index: draft.index,
        focus: focusDraft,
        resize: (side, f) =>
          resize(
            side,
            side === "start"
              ? seq.source(f)
              : seq.source(Math.max(0, f - 1)) + 1,
          ),
        cancel: () => {
          seek(cursor.current, false, false);
          setDraft(null);
          if (!draft.autoCount)
            setRange({
              start: seq.output(draft.bounds.start),
              end: seq.output(draft.bounds.end),
            });
        },
        count: draft.items.filter((c) => c.enabled).length,
        autoCount: draft.autoCount,
        apply: () => {
          try {
            const edits = draft.items.filter((c) => c.enabled);
            if (!edits.length || busy || failure.current) return;
            addEdits(edits, draft.origin);
            setDraft(null);
          } catch (e) {
            setError((e as Error).message);
          }
        },
      }
    : undefined;
  function adjust(side: "start" | "end", delta: number) {
    const c = { ...selected, locked: true };
    c[side] += delta;
    if (
      c.start < (cuts[active - 1]?.end ?? 0) ||
      c.end > (cuts[active + 1]?.start ?? frames) ||
      (c.start === 0 && c.end === frames) ||
      c.start >= c.end
    )
      return;
    const next = cuts.slice();
    next[active] = c;
    commit(next);
  }
  function decide(enabled: boolean) {
    if (!enabled && selected.editId && selected.covered?.length) {
      undoEdit(selected.editId);
      return;
    }
    const next = cuts.slice();
    next[active] = { ...selected, enabled, review: false, locked: true };
    if (filter === "待复核") {
      const i = next.findIndex((c) => c.review);
      if (i >= 0) {
        commit(next, true, i);
        return;
      } else setFilter("全部");
    }
    commit(next);
  }
  function toggleLock() {
    if (!selected || reviewing) return;
    const next = cuts.slice(),
      locked = !isLocked(selected);
    next[active] = { ...selected, locked };
    commit(next, true, active, true);
    setBanner(t(locked ? "lockOn" : "lockOff"));
  }
  function history(back: boolean) {
    if (draft || waiting || reviewing) return;
    const src = back ? undo : redo,
      dst = back ? redo : undo;
    const next = src.current.pop();
    if (next) {
      const removed = cuts.find(
        (c) => c.editId && !next.some((n) => n.editId === c.editId),
      );
      const added = next.find(
        (c) => c.editId && !cuts.some((n) => n.editId === c.editId),
      );
      returnTo.current = removed?.start ?? added?.start ?? null;
      dst.current.push(cuts);
      setFilter("全部");
      commit(next, false);
    }
  }
  function jump(direction: number) {
    if (draft) {
      focusDraft(clamp(draft.index + direction, 0, draft.items.length - 1));
      return;
    }
    const arr = seq.joints.map((c) => c.point);
    const f =
      direction > 0
        ? arr.find((x) => x > frame + 1)
        : arr.reverse().find((x) => x < frame - 1);
    if (f !== undefined) {
      setFilter("全部");
      const i = seq.joints.find((c) => c.point === f)!.index;
      if (i < 0) seek(f);
      else select(i);
    } else seek(direction > 0 ? seq.total - 1 : 0);
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (
        waiting ||
        document.querySelector(
          '.reviewDialog, [role="menu"], [role="dialog"]',
        ) ||
        e.isComposing ||
        e.defaultPrevented
      )
        return;
      const target = e.target as HTMLElement;

      if (
        target.isContentEditable ||
        (target.closest(
          "textarea,select,summary,input:not([type=range]),[role=menuitem]",
        ) &&
          !(draft && target.matches(".draftRow input") && e.code !== "Space"))
      )
        return;
      if (
        !e.metaKey &&
        !e.ctrlKey &&
        !e.altKey &&
        ["KeyJ", "KeyK", "KeyL", "Space", "Backspace", "Escape"].includes(
          e.code,
        )
      ) {
        if (e.code === "Escape") {
          if (trackReview) {
            trackReview.cancel();
            return;
          }
          if (slot !== null) stopAuditions();
          setRange(null);
          return;
        }
        if (e.code === "Backspace" && !range) return;
        e.preventDefault();
        if (e.repeat) return;
        if (e.code === "Backspace") {
          manualCut();
          return;
        }
        if (e.code === "KeyJ" || e.code === "KeyL")
          shuttle(e.code === "KeyJ" ? -1 : 1);
        else void start();
        return;
      }
      if (
        ["INPUT", "SELECT", "TEXTAREA"].includes(
          (e.target as HTMLElement)?.tagName,
        )
      )
        return;

      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        const n = e.key === "ArrowRight" ? 1 : -1;
        e.shiftKey ? jump(n) : seek(cursor.current + n);
      }
      if (e.code === "KeyZ" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        history(!e.shiftKey);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  const position = (i: number) =>
    time(Math.min(seq.points[i], seq.total - 1), fps);
  const context =
    selected &&
    rows
      .filter(
        (r) =>
          r.end <= selected.start / fps + 0.15 &&
          r.start < selected.start / fps - 0.2,
      )
      .sort((a, b) => b.end - a.end)[0];
  const reset = () => {
    if (!reviewing && window.confirm(t("resetQuestion"))) {
      setFilter("全部");
      commit(data.initial, true, 0);
    }
  };
  const openHistory = () => {
    halt();
    setShowReview(true);
  };
  const editDisabled =
    waiting ||
    busy ||
    processing ||
    project.saving ||
    failure.current ||
    !!project.disk.error;
  function requestEdit(from: "start" | "review") {
    if (editDisabled) return;
    halt();
    tasks.show(false);
    setShowReview(false);
    setConfirmation(from);
  }
  const commands = {
    start: { run: () => requestEdit("start"), disabled: editDisabled },
    refresh: { run: () => refresh("") },
    undo: {
      run: () => history(true),
      disabled: !undo.current.length || reviewing,
    },
    redo: {
      run: () => history(false),
      disabled: !redo.current.length || reviewing,
    },
    cut: { run: manualCut, disabled: !range || busy },
    log: {
      run: () => {
        halt();
        setDialog("history");
      },
    },
    restore: { run: reset, disabled: reviewing },
    play: { run: () => void start() },
    rewind: { run: () => shuttle(-1) },
    forward: { run: () => shuttle(1) },
    previous: { run: () => seek(frame - 1) },
    next: { run: () => seek(frame + 1) },
    prevCut: { run: () => jump(-1) },
    nextCut: { run: () => jump(1) },
    history: { run: openHistory },
    range: {
      run: () => {
        halt();
        setDialog("range");
      },
      disabled: !range || busy,
    },
    continuous: { run: toggleAuditions, disabled: !listen || busy },
    listen: {
      run: () => {
        const i = cues.findIndex((c) => c.listen);
        if (i < 0) return setBanner(t("emptyListen"));
        setSidebar(true);
        setFilter("建议试听");
        select(i);
      },
    },
    fit: { run: () => setFit((n) => n + 1) },
    sidebar: { run: () => setSidebar(!sidebar), checked: sidebar },
  };
  return (
    <>
      {draft ? (
        <header className="draftHeader">
          <img width="30" height="30" src="/logo.svg" alt="SnowFoxCut" />
          <strong>{t("rangeReview")}</strong>
          <span>{plan.name}</span>
          <span>
            {time(trackReview!.bounds.start, fps)} –{" "}
            {time(trackReview!.bounds.end, fps)}
          </span>
        </header>
      ) : (
        <Toolbar
          {...{
            job,
            jobs,
            switchJob,
            theme,
            setTheme,
            tasks,
            project,
            commands,
            pending,
          }}
          pause={halt}
          duration={seq.total}
        />
      )}
      {confirmation && (
        <AutoEditDialog
          projectName={plan.name}
          disk={project.disk}
          auto={project.auto}
          disabled={editDisabled}
          cancel={() => {
            setConfirmation(null);
            setShowReview(confirmation === "review");
          }}
          confirm={async (preset, settingsRevision) => {
            const revision = await project.ready();
            setConfirmation(null);
            await tasks.submit(url + "review", {
              revision,
              autosave: project.auto,
              confirmed: true,
              preset,
              settingsRevision,
            });
          }}
        />
      )}
      {showReview && (
        <Review
          job={job}
          revision={rev.current}
          fps={fps}
          isLong={isLong}
          disabled={editDisabled}
          refresh={refresh}
          onClose={() => setShowReview(false)}
          autosave={project.auto}
          startReview={() => requestEdit("review")}
          seekSource={(n) => seek(seq.output(n))}
        />
      )}
      {banner && !error && (
        <div className="alert" role="status">
          {banner}
        </div>
      )}
      {error && (
        <div role="alert" className="alert">
          {errorText(error)}
          {failure.current && (
            <button onClick={() => location.reload()}>{t("重新载入")}</button>
          )}
          {project.disk.error && (
            <button
              onClick={() =>
                tasks.submit(url + "reload", { revision: rev.current })
              }
            >
              {t("reload")}
            </button>
          )}
          <button aria-label={t("close")} onClick={() => setError("")}>
            <X />
          </button>
        </div>
      )}
      {dialog && (
        <SelectionDialog
          range={dialog === "range" ? range : null}
          items={localCuts}

          fps={fps}
          close={() => setDialog(null)}
          processing={processing}
          undo={undoEdit}
          focus={(id) => {
            setDialog(null);
            setFilter("全部");
            select(cuts.findIndex((c) => c.editId === id));
          }}
          submit={submitRange}
        />
      )}
      <main inert={waiting} className={sidebar || draft ? "" : "cc-wide"}>
        <section className="monitor">
          <div className="screen">
            <video
              ref={player.primary}
              onLoadedData={(e) => pictureReady(e.currentTarget)}
              onSeeked={(e) => pictureReady(e.currentTarget)}
              className={player.second ? "standby" : ""}
              preload="metadata"
              playsInline
              onClick={() => start()}
              onError={() =>
                (opening ? setLoadFailure : setError)(
                  "无法加载预览视频，请检查素材。",
                )
              }
            />
            {multi && (
              <video
                ref={player.secondary}
                onLoadedData={(e) => pictureReady(e.currentTarget)}
                onSeeked={(e) => pictureReady(e.currentTarget)}
                className={player.second ? "" : "standby"}
                muted
                preload="metadata"
                playsInline
                onClick={() => start()}
                onError={() =>
                  (opening ? setLoadFailure : setError)(
                    "无法加载预览视频，请检查素材。",
                  )
                }
              />
            )}
            {pointer && (
              <RecordingPointer
                data={pointer}
                url={mediaBase(url, picture.slot, multi)}
                video={player.active}
                frame={picture.frame}
              />
            )}
            {slot !== null ? (
              <b>
                {t("continuous")} · {slot + 1} / {list.clips.length}
              </b>
            ) : (
              mode !== "成片" && <b>{t(mode)}</b>
            )}
          </div>
          <div className="transport">
            <span className="timer" aria-label={t("成片时间")}>
              <small>{t("成片")}</small>
              <strong title={t("分:秒:帧")}>{time(frame, fps)}</strong>
              <span>/</span>
              {time(seq.total, fps)}
            </span>
            <div className="controls">
              <button
                aria-label={t("上个切点")}
                title={t("上个切点") + " " + keys.prevCut}
                onClick={() => jump(-1)}
              >
                <SkipBack />
              </button>
              <button
                title={t("上一帧 ←")}
                aria-label={t("上一帧")}
                onClick={() => seek(frame - 1)}
              >
                <StepBack />
              </button>
              <button
                className="shuttleButton"
                aria-label={t("快退")}
                title={t("J 快退，再按加速")}
                onClick={() => shuttle(-1)}
              >
                <Rewind />
              </button>
              <button
                className="play"
                aria-label={running ? t("暂停") : t("播放")}
                title={t("K 或空格播放 / 暂停")}
                onClick={() => start()}
              >
                {loading ? (
                  <LoaderCircle className="spin" />
                ) : running ? (
                  <Pause fill="currentColor" />
                ) : (
                  <Play fill="currentColor" />
                )}
              </button>
              <button
                className="shuttleButton"
                aria-label={t("快进")}
                title={t("L 正放，再按加速")}
                onClick={() => shuttle(1)}
              >
                <FastForward />
              </button>
              <button
                title={t("下一帧 →")}
                aria-label={t("下一帧")}
                onClick={() => seek(frame + 1)}
              >
                <StepForward />
              </button>
              <button
                title={t("下个切点") + " " + keys.nextCut}
                aria-label={t("下个切点")}
                onClick={() => jump(1)}
              >
                <SkipForward />
              </button>
            </div>
            <div className="options">
              <span
                className="speed"
                role="status"
                aria-label={t("播放速度")}
                title={t("J 快退 · K 播放或暂停 · L 快进，连续按键加速")}
              >
                {speed < 0 ? "◀ " : running ? "▶ " : ""}
                {Math.abs(speed)}×
              </span>
              <button
                title={t("静音")}
                aria-label={t("切换静音")}
                onClick={() => {
                  (audio.current ?? video.current!).muted = !muted;
                  setMuted(!muted);
                }}
              >
                {muted ? <VolumeX /> : <Volume2 />}
              </button>
              <button
                aria-label={t("全屏")}
                title={t("全屏")}
                onClick={() =>
                  video.current?.parentElement?.requestFullscreen()
                }
              >
                <Expand />
              </button>
            </div>
          </div>
        </section>
        {draft && current ? (
          <DraftPanel
            draft={draft}
            seq={seq}
            cuts={cuts}
            fps={fps}
            focus={focusDraft}
            toggle={(i) => {
              halt();
              setDraft({
                ...draft,
                index: i,
                items: draft.items.map((v, j) =>
                  i === j ? { ...v, enabled: !v.enabled } : v,
                ),
              });
              seek(seq.output(draft.items[i].start), false, false);
            }}
            adjust={(side, n) => {
              const next = resizeDraft(
                draft,
                cuts,
                seq,
                side,
                current[side] + n,
              );
              setDraft(next);
              seek(seq.output(next.items[next.index][side]), false, false);
            }}
            play={listenDraft}
            playing={listening}
            reset={() => {
              halt();
              let d = draft;
              const src = originals.current[draft.index];
              for (const edge of (src.start >= current.end
                ? ["end", "start"]
                : ["start", "end"]) as (keyof Range)[])
                d = resizeDraft(d, cuts, seq, edge, src[edge]);
              setDraft(d);
              seek(seq.output(d.items[d.index].start), false, false);
            }}
          />
        ) : (
          <aside hidden={!sidebar}>
            <div className="heading">
              <h2>{t("剪辑复核")}</h2>
              <span className="count">
                {cuts.length} {t("项")}
              </span>
              <div className="grow" />
              <PlaylistControls
                position={slot}
                count={listen}
                seconds={audition}
                playing={running || loading}
                toggle={toggleAuditions}
                move={(d) => auditionAll(list.clips[slot! + d].offset)}
                stop={stopAuditions}
              />
              <button
                title={t("恢复初始剪辑")}
                aria-label={t("恢复初始剪辑")}
                onClick={reset}
                disabled={reviewing}
              >
                <RotateCcw />
              </button>
            </div>
            {!!cuts.length && (
              <nav>
                {[
                  "全部",
                  "重录",
                  ...(listen ? ["建议试听"] : []),
                  ...(!listen || pending ? ["待复核"] : []),
                ].map((f) => (
                  <button
                    key={f}
                    className={filter === f ? "chosen" : ""}
                    aria-pressed={filter === f}
                    onClick={() => changeFilter(f)}
                  >
                    {t(f)}
                    {f === "重录"
                      ? " " + retakes
                      : f === "待复核"
                        ? " " + pending
                        : f === "建议试听"
                          ? " " + listen
                          : ""}
                    {f === "建议试听" && highlights > 0 && (
                      <span className="priorityBadge" title={priorityTitle}>
                        <TriangleAlert aria-hidden="true" />
                        {t("重点")} {highlights}
                      </span>
                    )}
                  </button>
                ))}
              </nav>
            )}
            {!cuts.length && (
              <div className="cc-welcome">
                <Sparkles />
                <strong>{t("emptyCuts")}</strong>
              </div>
            )}
            {!!cuts.length && (
              <div className="items">
                {visible.map((i) => {
                  const c = cues[i];
                  return (
                    <button
                      key={i}
                      ref={i === active ? activeRef : null}
                      data-state={seq.markers[i].state}
                      data-priority={c.longSpeech || undefined}
                      aria-pressed={i === active}
                      className={"item " + (i === active ? "current" : "")}
                      onClick={() => select(i)}
                    >
                      <span
                        className="order"
                        title={t("对应时间线上的同号标记")}
                      >
                        {pad(i + 1)}
                      </span>
                      <span>
                        {t(c.kind.replace("疑似", ""))}
                        {isLocked(c) && (
                          <LockKeyhole
                            className="item-lock"
                            aria-label={t("protectedHint")}
                          />
                        )}
                        {c.listen && !c.longSpeech && (
                          <Headphones
                            className="listenDot"
                            aria-label={t("建议试听")}
                          />
                        )}
                      </span>
                      <span className="when" title={t("成片切点 · 分:秒:帧")}>
                        {position(i)}
                      </span>
                      <span className="delta">
                        {c.longSpeech ? (
                          <span className="priorityBadge" title={priorityTitle}>
                            <TriangleAlert aria-hidden="true" />
                            {t("已剪")} {((c.end - c.start) / fps).toFixed(1)}{" "}
                            {t("秒")}
                          </span>
                        ) : c.review ? (
                          t("待复核")
                        ) : c.enabled ? (
                          "−" + ((c.end - c.start) / fps).toFixed(1) + " s"
                        ) : (
                          t("已保留")
                        )}
                      </span>
                    </button>
                  );
                })}
                {!!cuts.length && !visible.length && (
                  <div className="none">{t("没有符合条件的剪口")}</div>
                )}
              </div>
            )}
            {selected && positionInFilter >= 0 && (
              <section className="detail">
                <div className="subhead">
                  <h3>
                    {t("复核")} {pad(active + 1)} · {t(selected.kind)}
                  </h3>
                  <small
                    className={priority ? "priorityBadge" : undefined}
                    title={priority ? priorityTitle : undefined}
                  >
                    {priority
                      ? t("重点试听")
                      : selected.review
                        ? t("待复核")
                        : selected.enabled
                          ? t("已剪去")
                          : t("已保留")}
                  </small>
                  <div className="grow" />
                  <button
                    className="pin"
                    onClick={toggleLock}
                    disabled={reviewing}
                    aria-pressed={isLocked(selected)}
                    title={t(isLocked(selected) ? "unprotect" : "protect")}
                    aria-label={t(isLocked(selected) ? "unprotect" : "protect")}
                  >
                    {isLocked(selected) ? <LockKeyhole /> : <LockKeyholeOpen />}
                  </button>
                  <button
                    disabled={previousCut === undefined}
                    aria-label={t("上一处")}
                    onClick={() => select(previousCut)}
                  >
                    <ChevronLeft />
                  </button>
                  <button
                    disabled={nextCut === undefined}
                    aria-label={t("下一处")}
                    onClick={() => select(nextCut)}
                  >
                    <ChevronRight />
                  </button>
                </div>
                <div className="words" key={active}>
                  <p
                    className={
                      ["重录", "重复", "补录衔接", "旁人说话", "残留半句"].some(
                        (k) => selected.kind.includes(k),
                      ) && selected.enabled
                        ? "deleted"
                        : ""
                    }
                  >
                    {selected.kind === "整段重录" && t("第一遍节选 · ")}
                    {(["手动选区", "原录空白", "残留半句"].includes(
                      selected.text,
                    )
                      ? t(selected.text)
                      : selected.text) ||
                      context?.text ||
                      t("原录停顿")}
                  </p>
                  {selected.after &&
                    selected.after !== "保留讲话前后的自然余量。" && (
                      <p>
                        {selected.kind === "整段重录" && t("重讲节选 · ")}
                        {selected.after}
                      </p>
                    )}
                  {note &&
                    selected.origin !== "手动" &&
                    note !== selected.after &&
                    note !== selected.text && (
                      <details className="disclosure cut-reason">
                        <summary>{t("whyCut")}</summary>
                        <p>{note}</p>
                      </details>
                    )}
                </div>
                <div className="bounds">
                  <small title={t("原录时间 · 分:秒:帧")}>{t("原录")}</small>
                  {(["start", "end"] as const).map((side) => (
                    <div key={side}>
                      <small>{side === "start" ? t("入") : t("出")}</small>
                      <button
                        aria-label={side + "-1"}
                        title={t("提前一帧")}
                        onClick={() => adjust(side, -1)}
                      >
                        <ChevronLeft />
                      </button>
                      {time(selected[side], fps)}
                      <button
                        aria-label={side + "+1"}
                        title={t("延后一帧")}
                        onClick={() => adjust(side, 1)}
                      >
                        <ChevronRight />
                      </button>
                    </div>
                  ))}
                </div>
                <div className="auditions">
                  {(["原录", "选区", "剪后试听"] as Mode[]).map((kind) => (
                    <button
                      key={kind}
                      title={
                        kind === "选区"
                          ? t(
                              selected.enabled
                                ? "只听剪掉的内容"
                                : "listenSelection",
                            )
                          : t(kind)
                      }
                      className={mode === kind ? "chosen" : ""}
                      onClick={() =>
                        mode === kind ? seek(seq.points[active]) : start(kind)
                      }
                    >
                      {mode === kind ? <Pause /> : <Play />}
                      {kind === "选区"
                        ? t(
                            selected.enabled
                              ? "listenRemoved"
                              : "listenSelection",
                          )
                        : t(kind === "原录" ? "listenSource" : "listenEdited")}
                    </button>
                  ))}
                </div>
                <div className="decision">
                  {(selected.enabled || selected.review) && (
                    <button onClick={() => decide(false)}>
                      <Undo2 />
                      {selected.review ? t("保留原录") : t("恢复这一段")}
                    </button>
                  )}
                  {(!selected.enabled || selected.review) && (
                    <button className="primary" onClick={() => decide(true)}>
                      <Scissors />
                      {t("采用剪口")}
                    </button>
                  )}
                </div>
              </section>
            )}
          </aside>
        )}
      </main>
      <Timeline
        review={trackReview}
        linked={data.disk.linked}
        fitKey={fit}
        {...{
          job,
          mapping,
          firstPicture:
            firstPicture &&
            (!data.mediaCount || !!pointers) &&
            (!pointer || sprite),
          opening: waiting,
          onPaint: setPainted,
          onLoadFailure: setLoadFailure,
          loadError,
          retryOpen,
          recordings: multi ? mediaCount : undefined,
          seq,
          fps,
          wave,
          frame,
          dark,
          seek,
          active,
          playing: running,
          range,
          setRange,
        }}
        select={(i) => {
          setFilter("全部");
          setSidebar(true);
          select(i);
        }}
        manual={manualCut}
        localReview={() => {
          halt();
          setDialog("range");
        }}
        locked={processing || reviewing || tasks.busy || failure.current}
        undo={
          !reviewing && undo.current.length ? () => history(true) : undefined
        }
        redo={
          !reviewing && redo.current.length ? () => history(false) : undefined
        }
      />
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <SettingsProvider>
    <App />
  </SettingsProvider>,
);
