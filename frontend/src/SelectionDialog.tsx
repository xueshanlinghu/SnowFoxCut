import { txt as tr, errorText } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { History, LoaderCircle, Sparkles, X } from "lucide-react";
import { time, type Cut } from "./model";
import { type Range } from "./editing";
import type { ReviewRequest } from "./selectionReview";
type Props = {
  range: Range | null;
  items: Cut[];
  fps: number;
  close: () => void;
  undo: (id: string) => void;
  focus: (id: string) => void;
  submit: (options: ReviewRequest) => Promise<void>;
  processing: boolean;
};
export function SelectionDialog({
  range,
  items,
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
  const [focused, setFocused] = useState(false);
  const [direct, setDirect] = useState(
    () => localStorage.getItem("snowfoxcut.selectionAction") === "cut",
  );
  const localOnly = focused && picked.length === 1 && picked[0] === "pause";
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
          {range ? (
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
                className="scopeSwitch"
                role="group"
                aria-label={tr("chooseIssue")}
              >
                {[false, true].map((f) => (
                  <button
                    key={String(f)}
                    disabled={processing}
                    aria-pressed={focused === f}
                    onClick={() => setFocused(f)}
                  >
                    {tr(f ? "focusReview" : "allReview")}
                  </button>
                ))}
              </div>
              {focused && (
                <div className="issueGroups">
                  {["speech", "pause", "noise"].map((k) => (
                    <label key={k}>
                      <input
                        type="checkbox"
                        disabled={processing}
                        checked={picked.includes(k)}
                        onChange={() =>
                          setPicked((a) =>
                            a.includes(k)
                              ? a.filter((t) => t !== k)
                              : [...a, k],
                          )
                        }
                      />
                      {tr("group_" + k)}
                    </label>
                  ))}
                </div>
              )}
              <div className="selection-impact">
                {tr(
                  localOnly
                    ? "pauseLocal"
                    : !focused || picked.includes("speech")
                      ? "rangeHistoryRisk"
                      : "rangeRisk",
                )}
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
        {range && (
          <div className="reviewFoot rangeFoot">
            <label>
              <input
                type="checkbox"
                checked={direct}
                disabled={processing}
                onChange={(e) => setDirect(e.target.checked)}
              />
              {tr("directEdit")}
            </label>
            <div className="grow" />
            <button onClick={dismiss} disabled={processing}>
              {tr("取消")}
            </button>
            <button
              className="primary"
              disabled={processing || (focused && !picked.length)}
              onClick={async () => {
                setMessage("");
                const action = direct ? "cut" : "preview";
                localStorage.setItem("snowfoxcut.selectionAction", action);
                try {
                  await submit({
                    scope: focused ? "focus" : "all",
                    groups: focused ? picked : [],
                    action,
                  });
                } catch (e) {
                  setMessage(errorText(e));
                }
              }}
            >
              {processing ? <LoaderCircle className="spin" /> : <Sparkles />}
              {tr(direct ? "runAndCut" : "runPreview")}
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
