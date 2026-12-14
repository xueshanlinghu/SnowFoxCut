import { txt as tr, errorText } from "./i18n";

import { presetLabel } from "./PresetSelect";
import { useEffect, useState } from "react";
import { Sparkles, X } from "lucide-react";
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
  const [report, setReport] = useState<Report>({ state: "idle" });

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
      }}
      onClick={() => onClose()}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label={tr("AI 语义复核")}
        className="reviewDialog"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="reviewHead">
          <Sparkles />
          <h2>{tr("AI 语义复核")}</h2>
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
            <p role="status">
              {report.message}
              {tr("… 可以关闭窗口，任务会继续运行。")}
            </p>
          ) : ready || history ? (
            <div className="report">
              <small>
                {history
                  ? tr("上次复核 · 原录时间 · 当前剪辑可能已调整")
                  : tr("复核完成 · 原录时间 · 尚未改动时间线")}
              </small>
              {report.preset && (
                <p>
                  <strong>{tr("choosePreset")}</strong>
                  {presetLabel(report.preset)}
                </p>
              )}
              {report.automatic && (
                <p>
                  <strong>{tr("自动试剪")}</strong>
                  {tr("剪口统计", {
                    removed: appliedCount,
                    kept: (report.cuts?.length ?? 0) - appliedCount,
                  })}
                </p>
              )}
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
                      removed: report.joins.filter((j) => j.enabled).length,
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
                              j.pauseOnly.reduce((n, [a, b]) => n + b - a, 0) /
                              fps
                            ).toFixed(2) +
                            tr(" 秒")
                          : j.enabled
                            ? tr("通过校验")
                            : tr("保留原录")}
                      </span>
                      <span>{j.reason}</span>
                    </button>
                  ))}
                  <h3>{tr("最终剪口")}</h3>
                </>
              ) : null}
              {report.cuts?.map((c, i) => (
                <button
                  className="proposal"
                  key={i}
                  onClick={() => {
                    onClose();
                    seekSource(c.start);
                  }}
                >
                  <span className="proposalTitle">
                    <time>{time(c.start, fps)}</time>
                    <span>
                      {tr(c.kind)} ·{" "}
                      {c.review
                        ? tr("待复核")
                        : c.enabled
                          ? tr("已剪去")
                          : tr("已保留")}
                      {c.listen && !isLong(c) ? tr(" · 建议试听") : ""}
                    </span>
                    {isLong(c) && (
                      <span className="priorityBadge">
                        {tr("重点试听 · 含较长讲解 · 已剪")}{" "}
                        {((c.end - c.start) / fps).toFixed(1)} {tr("秒")}
                      </span>
                    )}
                  </span>
                  <span>{c.note || c.after}</span>
                </button>
              ))}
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
              {history ? (
                <p>{tr("agentUse")}</p>
              ) : (
                <p>{tr("新增或改动边界的删段会保留待审。")}</p>
              )}
            </div>
          ) : (
            <>
              {(report.state === "failed" || report.state === "stale") && (
                <p>{report.message}</p>
              )}
              <p>{tr("reviewDesc")}</p>
              <p>{tr("agentUse")}</p>
              <p>
                {tr(
                  "自动压缩无讲解的操作和等待。涉及口播或复查新增的剪口，会先拼接声音并重新转写。校验发现丢词、自然强调或证据不足时保留原录。",
                )}
              </p>
            </>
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
          <button onClick={() => onClose()}>
            {running ? tr("后台运行") : tr("关闭")}
          </button>
          {!running && (
            <button
              className="primary"
              disabled={disabled || waiting}
              onClick={() => act(ready ? "accept" : "review")}
            >
              {ready
                ? tr("载入建议")
                : history
                  ? tr("重新复核并试剪")
                  : tr("复核并自动试剪")}
            </button>
          )}
        </div>
      </section>
    </div>
  );
}
