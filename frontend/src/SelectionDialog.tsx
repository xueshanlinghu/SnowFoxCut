import { txt as tr, errorText } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { History, LoaderCircle, Sparkles, X } from "lucide-react";
import { time, type Cut } from "./model";
import type { Range } from "./editing";
type Props = {
  range: Range | null;
  items: Cut[];
  types: string[];
  fps: number;
  close: () => void;
  undo: (id: string) => void;
  focus: (id: string) => void;
  submit: (types: string[]) => Promise<void>;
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
  processing,
}: Props) {
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    return () => previous?.focus({ preventScroll: true });
  }, []);
  const [picked, setPicked] = useState<string[]>([]);
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (!processing) return;
    setElapsed(0);
    const timer = window.setInterval(() => setElapsed((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, [processing]);
  const [message, setMessage] = useState("");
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
        className="reviewDialog"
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
          {range ? (
            <>
              <p className="selectionTime">
                {tr("成片")}　{time(range.start, fps)} – {time(range.end, fps)}
                　·　
                {((range.end - range.start) / fps).toFixed(2)} {tr("秒")}
              </p>
              <h3>{tr("这段有哪些问题？可多选")}</h3>
              <div className="choices">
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
              {picked.includes("旁人说话") && (
                <p>{tr("仅在停下重讲时剪去第一遍。连续口播时保留。")}</p>
              )}
              <p className="explain">
                {tr(
                  "向剪辑 Agent 发送选区及前后各最多 5 秒的转写、声音特征和操作时间。重录或重复表达会额外调用一次剪辑 Agent 校验剪后转写。只在选区内自动剪切，可撤销。音视频留在本机。",
                )}
              </p>
              {processing && (
                <p role="status">
                  {tr("正在核对局部声音和上下文…")} {elapsed} {tr("秒")}
                </p>
              )}
              {message && <p role="alert">{errorText(message)}</p>}
            </>
          ) : (
            <>
              {!items.length ? (
                <p>
                  {tr(
                    "还没有新增剪口。在视频或波形上拖选，再按 Backspace 或使用选区 AI 复核。",
                  )}
                </p>
              ) : (
                <small>
                  {tr(
                    "按添加顺序排列，时间为原录时间。点记录可定位，撤回会恢复对应片段。",
                  )}
                </small>
              )}
              {items.map((c) => (
                <div className="editRow" key={c.editId}>
                  <button onClick={() => focus(c.editId!)}>
                    <strong>
                      {tr(c.origin || "")} · {tr(c.kind)}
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
        <div className="reviewFoot">
          <button onClick={dismiss} disabled={processing}>
            {range ? tr("取消") : tr("关闭")}
          </button>
          {range && (
            <button
              className="primary"
              disabled={processing || !picked.length}
              onClick={async () => {
                setMessage("");
                try {
                  await submit(picked);
                } catch (e) {
                  setMessage((e as Error).message);
                }
              }}
            >
              {processing ? <LoaderCircle className="spin" /> : <Sparkles />}
              {tr("复核并自动剪切")}
            </button>
          )}
        </div>
      </section>
    </div>
  );
}
