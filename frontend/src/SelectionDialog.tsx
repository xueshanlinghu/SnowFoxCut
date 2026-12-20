import { txt as tr, errorText } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { History, LoaderCircle, Sparkles, X } from "lucide-react";
import { compose, time, type Cut, type Sequence } from "./model";
import { insertEdits, type Range } from "./editing";
import { playbackSpans, spliceAudio } from "./playback";
type Props = {
  range: Range | null;
  items: Cut[];
  types: string[];
  fps: number;
  close: () => void;
  undo: (id: string) => void;
  focus: (id: string) => void;
  submit: (types: string[]) => Promise<Cut | undefined>;
  apply: (cut: Cut) => void;
  sequence: Sequence;
  audioUrl: string;
  cuts: Cut[];
  frames: number;
  processing: boolean;
};
export function SelectionDialog({
  range,
  items,
  types,
  fps,
  close,
  undo,
  focus,
  submit,
  apply,
  sequence,
  audioUrl,
  cuts,
  frames,
  processing,
}: Props) {
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    return () => previous?.focus({ preventScroll: true });
  }, []);
  const [picked, setPicked] = useState<string[]>([]);
  const localOnly = picked.length === 1 && picked[0] === "长停顿";
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (!processing) return;
    setElapsed(0);
    const timer = window.setInterval(() => setElapsed((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, [processing]);
  const [message, setMessage] = useState("");
  const [suggestion, suggest] = useState<Cut>();
  const [playing, play] = useState("");
  const player = useRef<HTMLAudioElement | null>(null);
  const token = useRef(0);
  function stop() {
    token.current++;
    if (player.current) {
      player.current.pause();
      URL.revokeObjectURL(player.current.src);
      player.current = null;
    }
  }
  useEffect(() => stop, []);
  async function audition(kind: string, c: Cut) {
    stop();
    if (playing === kind) {
      play("");
      return;
    }
    play(kind);
    const id = token.current;
    try {
      const trial =
        kind === "playAfter"
          ? compose(insertEdits(cuts, [{ ...c, enabled: true }]), frames)
          : sequence;
      const response = await fetch(audioUrl);
      if (!response.ok) throw Error(tr("读取录音失败"));
      const data = await response.arrayBuffer();
      if (id !== token.current) return;
      const spans = playbackSpans(
        trial,
        Math.max(0, trial.output(c.start) - fps * 3),
        Math.min(trial.total, trial.output(c.end) + fps * 3),
      );
      const audio = new Audio(
        URL.createObjectURL(spliceAudio(data, fps, spans)),
      );
      player.current = audio;
      audio.onended = () => {
        if (token.current === id) {
          stop();
          play("");
        }
      };
      await audio.play();
    } catch (e) {
      if (id === token.current) {
        stop();
        play("");
        setMessage(errorText(e));
      }
    }
  }
  const title = range ? "选区 AI 复核" : "新增剪口记录";
  const dismiss = () => {
    if (!processing) close();
  };
  return (
    <div
      className="shade"
      onClick={dismiss}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === "Escape") dismiss();
        if (e.key === "Tab" && panel.current) {
          const controls = Array.from(
            panel.current.querySelectorAll<HTMLElement>(
              "button:enabled, input:enabled, [tabindex='0']",
            ),
          );
          const first = controls[0],
            last = controls[controls.length - 1];
          if (
            e.shiftKey &&
            (document.activeElement === first ||
              document.activeElement === panel.current)
          ) {
            e.preventDefault();
            last?.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first?.focus();
          }
        }
      }}
    >
      <section
        ref={panel}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        className="reviewDialog selectionDialog"
        aria-label={tr(title)}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="reviewHead">
          {range ? <Sparkles /> : <History />}
          <h2>{tr(title)}</h2>
          <div className="grow" />
          <button
            aria-label={tr("关闭窗口")}
            disabled={processing}
            onClick={dismiss}
          >
            <X />
          </button>
        </div>
        <div className="reviewBody" tabIndex={0}>
          {suggestion ? (
            <>
              <strong>
                {tr("reviewMaybe", { kind: tr(suggestion.kind) })} ·{" "}
                {time(sequence.output(suggestion.start), fps)} –{" "}
                {time(sequence.output(suggestion.end), fps)}
              </strong>
              <div className="suggest-audio">
                {["playBefore", "playAfter"].map((kind) => (
                  <button
                    key={kind}
                    aria-pressed={playing === kind}
                    onClick={() => void audition(kind, suggestion)}
                  >
                    {tr(playing === kind ? "stop" : kind)}
                  </button>
                ))}
              </div>
              {message && <p role="alert">{message}</p>}
            </>
          ) : range ? (
            <>
              <div className="selectionTime">
                <span>
                  {tr("成片")} {time(range.start, fps)} – {time(range.end, fps)}
                </span>
                <span>
                  {((range.end - range.start) / fps).toFixed(2)} {tr("秒")}
                </span>
              </div>
              <div
                className="choices"
                role="group"
                aria-label={tr("chooseIssue")}
              >
                {types.map((t) => (
                  <label key={t}>
                    <input
                      type="checkbox"
                      checked={picked.includes(t)}
                      disabled={processing}
                      onChange={() =>
                        setPicked((prev) =>
                          prev.includes(t)
                            ? prev.filter((v) => v !== t)
                            : [...prev, t],
                        )
                      }
                    />
                    {tr(t)}
                  </label>
                ))}
              </div>
              {picked.includes("旁人说话") && <p>{tr("interruptionRule")}</p>}
              <div className="selection-impact" aria-live="polite">
                <p>{tr(localOnly ? "pauseLocal" : "rangeRisk")}</p>
                {picked.some((k) =>
                  ["重录", "重复表达", "旁人说话", "残留半句"].includes(k),
                ) && <p>{tr("extraCheck")}</p>}
              </div>
              {processing && (
                <p role="status">
                  {tr(
                    localOnly ? "checkingPause" : "正在核对局部声音和上下文…",
                  )}{" "}
                  {elapsed} {tr("秒")}
                </p>
              )}
              {message && <p role="alert">{errorText(message)}</p>}
            </>
          ) : (
            <>
              {items.length ? (
                <h3>{tr("rawTimes")}</h3>
              ) : (
                <p>{tr("logEmpty")}</p>
              )}
              {items.map((c) => (
                <div className="editRow" key={c.editId}>
                  <button onClick={() => focus(c.editId!)}>
                    <strong>
                      {c.origin && !c.kind.startsWith(c.origin)
                        ? tr(c.origin) + " · "
                        : ""}
                      {tr(c.kind)}
                    </strong>
                    <small>
                      {time(c.start, fps)} – {time(c.end, fps)}
                    </small>
                  </button>
                  <button className="restore" onClick={() => undo(c.editId!)}>
                    {tr("撤回")}
                  </button>
                </div>
              ))}
            </>
          )}
        </div>
        {suggestion ? (
          <div className="reviewFoot">
            <button
              onClick={() => {
                stop();
                play("");
                suggest(undefined);
                setMessage("");
              }}
            >
              {tr("changeTypes")}
            </button>
            <button className="primary" onClick={() => apply(suggestion)}>
              {tr("applySuggestion")}
            </button>
          </div>
        ) : (
          range && (
            <div className="reviewFoot">
              <button onClick={dismiss} disabled={processing}>
                {tr("取消")}
              </button>
              <button
                className="primary"
                disabled={processing || !picked.length}
                onClick={async () => {
                  setMessage("");
                  try {
                    suggest(await submit(picked));
                  } catch (e) {
                    setMessage((e as Error).message);
                  }
                }}
              >
                {processing ? <LoaderCircle className="spin" /> : <Sparkles />}
                {tr(localOnly ? "trimPauses" : "selectedCut")}
              </button>
            </div>
          )
        )}
      </section>
    </div>
  );
}
