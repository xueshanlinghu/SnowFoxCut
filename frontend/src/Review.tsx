import { txt as tr, errorText } from "./i18n";

import { presetLabel } from "./PresetSelect";
import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Headphones, History, X } from "lucide-react";
import { request, time, type Cut } from "./model";
type Flag = { start: number; end: number; reason: string };
type Report = {
  state: string;
  automatic?: boolean;
  preset?: string;
  message?: string;
  summary?: string[];
  joins?: {
    id: number;
    start: number;
    end: number;
    late: boolean;
    disputed?: boolean;
    pauseOnly?: [number, number][];
    reason: string;
    enabled: boolean;
  }[];
  paragraphs?: { checked: number; applied: number };
  cuts?: Cut[];
  flags?: Flag[];
  revision?: number;
  run?: string;
};
type Props = {
  job: string;
  revision: number;
  disabled: boolean;
  fps: number;
  isLong: (cut: Cut) => boolean;
  seekSource: (n: number) => void;
  onClose: () => void;
  autosave: boolean;
  startReview: () => void;
  refresh: (notice: string) => Promise<void>;
};
export function Review({
  job,
  revision,
  disabled,
  fps,
  isLong,
  seekSource,
  onClose,
  autosave,
  startReview,
  refresh,
}: Props) {
  const [report, setReport] = useState<Report>({ state: "loading" });

  const [expanded, setExpanded] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [waiting, setWaiting] = useState(false);
  const url = "/" + job + "/";
  const running = report.state === "running";
  const history = report.state === "applied" && !!report.summary;
  const appliedCount = report.cuts?.filter((c) => c.enabled).length ?? 0;
  const ready = report.state === "ready" && report.revision === revision;
  useEffect(() => {
    let active = true,
      timer: number;
    async function poll() {
      try {
        const r = await request<Report>(url + "review");
        if (!active) return;
        setError("");
        setReport(r);
        if (r.state === "running") timer = window.setTimeout(poll, 2000);
      } catch (e) {
        if (active) {
          setError((e as Error).message);
          timer = window.setTimeout(poll, 4000);
        }
      }
    }
    poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [job, running, revision, disabled]);
  async function act(action: "accept" | "review" | "restore") {
    if (
      action === "restore" &&
      !window.confirm(
        tr("回到本轮 AI 复核前的时间线？本轮开始后的调整会一并撤回。"),
      )
    )
      return;
    setWaiting(true);
    setError("");
    try {
      if (action === "review") {
        startReview();
        return;
      }
      const r = await request<{ disk: { error?: string } }>(url + action, {
        revision,
        run: report.run,
        autosave,
      });
      onClose();
      await refresh(
        r.disk.error ||
          (action === "restore"
            ? tr("已回到复核前的时间线")
            : tr("已载入历史建议")),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setWaiting(false);
    }
  }
  return (
    <div
      className="shade"
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === "Escape") onClose();
        if (e.key === "Tab") {
          const controls = Array.from(
            e.currentTarget.querySelectorAll<HTMLElement>(
              'button:enabled, summary, [tabindex="0"]',
            ),
          ).filter((el) => el.getClientRects().length > 0);
          const first = controls[0],
            last = controls.at(-1);
          if (
            first &&
            last &&
            (e.shiftKey ? first : last) === document.activeElement
          ) {
            e.preventDefault();
            (e.shiftKey ? last : first).focus();
          }
        }
      }}
      onClick={() => onClose()}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label={tr("history")}
        className="reviewDialog"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="reviewHead">
          <History />
          <h2>{tr("history")}</h2>
          {(ready || history) && (
            <small>
              {report.cuts?.length ?? 0} {tr("项建议")}
            </small>
          )}
          <span className="grow" />
          <button
            autoFocus
            aria-label={tr("关闭复核")}
            onClick={() => onClose()}
          >
            <X />
          </button>
        </div>
        <div
          className="reviewBody"
          tabIndex={0}
          role="region"
          aria-label={tr("复核内容")}
          key={report.state}
        >
          {running ? (
            <p role="status">{report.message}</p>
          ) : ready || history ? (
            <div className="report">
              <div className="report-overview">
                <h3>{tr(history ? "reviewResults" : "pendingResults")}</h3>
                {report.automatic && (
                  <span>
                    {tr("reviewStats", {
                      removed: appliedCount,
                      kept: (report.cuts?.length ?? 0) - appliedCount,
                    })}
                  </span>
                )}
                {report.preset && <span>{presetLabel(report.preset)}</span>}
              </div>
              {(report.paragraphs ||
                !!report.summary?.length ||
                !!report.joins?.length) && (
                <details className="disclosure">
                  <summary>{tr("checkDetails")}</summary>
                  <div className="report report-analysis">
                    {report.paragraphs && (
                      <p>
                        <strong>{tr("整段重录")}</strong>
                        {tr("重录统计", {
                          checked: report.paragraphs.checked,
                          applied: report.paragraphs.applied,
                        })}
                      </p>
                    )}
                    {report.summary?.map((s, i) => (
                      <p key={i}>
                        <strong>{i === 0 ? tr("初审") : tr("复查")}</strong>
                        {s}
                      </p>
                    ))}
                    {report.joins?.length ? (
                      <>
                        <p className="joinSummary">
                          <strong>{tr("剪后语义校验")}</strong>
                          {tr("校验统计", {
                            total: report.joins.length,
                            removed: report.joins.filter((j) => j.enabled)
                              .length,
                            kept: report.joins.filter((j) => !j.enabled).length,
                          })}
                        </p>
                        {report.joins.map((j) => (
                          <button
                            key={j.id}
                            className="proposal joinResult"
                            onClick={() => {
                              onClose();
                              seekSource(j.pauseOnly?.[0]?.[0] ?? j.start);
                            }}
                          >
                            <span className="proposalTitle">
                              <time>{time(j.start, fps)}</time>
                              {j.disputed
                                ? tr("两轮意见不同 · ")
                                : j.late
                                  ? tr("复查新增或调整 · ")
                                  : ""}
                              {j.pauseOnly
                                ? tr("保留口播 · 仅剪静音 ") +
                                  (
                                    j.pauseOnly.reduce(
                                      (n, [a, b]) => n + b - a,
                                      0,
                                    ) / fps
                                  ).toFixed(2) +
                                  tr(" 秒")
                                : j.enabled
                                  ? tr("通过校验")
                                  : tr("保留原录")}
                            </span>
                            <span>{j.reason}</span>
                          </button>
                        ))}
                      </>
                    ) : null}
                  </div>
                </details>
              )}
              {!!report.cuts?.length && (
                <div className="result-list">
                  <h3 className="result-heading">
                    {tr("rawTimes")}
                    <span>{tr("previousResult")}</span>
                  </h3>
                  {report.cuts.map((c, i) => {
                    const long = isLong(c);
                    const reason = c.note || c.after;
                    const opened = expanded === i;
                    const Chevron = opened ? ChevronUp : ChevronDown;
                    return (
                      <div key={i} className="result-row">
                        <button
                          className="proposal"
                          onClick={() => {
                            onClose();
                            seekSource(c.start);
                          }}
                        >
                          <span className="proposalTitle">
                            <time>{time(c.start, fps)}</time>
                            <span>{tr(c.kind)}</span>
                            {c.listen && !long && (
                              <Headphones
                                className="result-listen"
                                aria-label={tr("建议试听")}
                              />
                            )}
                            {long ? (
                              <span className="priorityBadge">
                                {tr("重点试听")} · {tr("已剪")}{" "}
                                {((c.end - c.start) / fps).toFixed(1)}{" "}
                                {tr("秒")}
                              </span>
                            ) : (
                              <span className="result-state">
                                {tr(
                                  c.review
                                    ? "待复核"
                                    : c.enabled
                                      ? "已剪去"
                                      : "已保留",
                                )}
                              </span>
                            )}
                          </span>
                        </button>
                        {reason && (
                          <button
                            className="result-reason"
                            aria-expanded={opened}
                            aria-controls={"reason-" + i}
                            aria-label={tr("whyCut") + " " + time(c.start, fps)}
                            title={tr("whyCut")}
                            onClick={() => setExpanded(opened ? null : i)}
                          >
                            <Chevron />
                          </button>
                        )}
                        {reason && (
                          <p hidden={!opened} id={"reason-" + i}>
                            {reason}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
              {!!report.flags?.length && (
                <h3>{tr("未自动定位，请在原录核对")}</h3>
              )}
              {report.flags?.map((f, i) => (
                <button
                  key={i}
                  className="proposal"
                  onClick={() => {
                    onClose();
                    seekSource(Math.round(f.start * fps));
                  }}
                >
                  <span className="proposalTitle">
                    <time>{time(Math.round(f.start * fps), fps)}</time>
                  </span>
                  <span>{f.reason}</span>
                </button>
              ))}
              {ready && <p>{tr("新增或改动边界的删段会保留待审。")}</p>}
            </div>
          ) : (
            !error && (
              <p role="status">
                {report.message ||
                  tr(report.state === "loading" ? "working" : "noHistory")}
              </p>
            )
          )}
          {error && <p role="alert">{errorText(error)}</p>}
        </div>
        <div className="reviewFoot">
          {history && report.automatic && (
            <button
              className="rollback"
              disabled={disabled || waiting}
              onClick={() => act("restore")}
            >
              {tr("回退到复核前")}
            </button>
          )}
          {running && <button onClick={onClose}>{tr("后台运行")}</button>}
          {!running && (
            <button
              className="primary"
              disabled={disabled || waiting || report.state === "loading"}
              onClick={() => act(ready ? "accept" : "review")}
            >
              {ready
                ? tr("载入建议")
                : history
                  ? tr("reviewAgain")
                  : tr("start")}
            </button>
          )}
        </div>
      </section>
    </div>
  );
}
