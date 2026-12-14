import * as Popover from "@radix-ui/react-popover";
import {
  CheckCircle2,
  Circle,
  CircleAlert,
  Clapperboard,
  ChevronDown,
  ListChecks,
  LoaderCircle,
  Minus,
  FolderOpen,
  Sparkles,
} from "lucide-react";
import { txt as t, osText, errorText } from "./i18n";
import { presetLabel } from "./PresetSelect";
import type { Command } from "./desktopTypes";
import { keys } from "./platform";
import { request } from "./model";
import type { TaskController, Task } from "./useTasks";
const clock = (s: number) =>
  String(Math.floor(s / 60)).padStart(2, "0") +
  ":" +
  String(Math.floor(s % 60)).padStart(2, "0");
const stages = {
  download: ["download"],
  open: ["picker", "inspect", "timeline", "preview", "combine", "wave"],
  edit: ["inspect", "transcribe", "detect", "scan", "verify", "saving"],
  render: ["picker", "render", "validate"],
};
function index(q: Task) {
  const step =
    (
      {
        paragraph: "scan",
        audit: "scan",
        join: "verify",
        analyze: "scan",
        results: "saving",
      } as Record<string, string>
    )[q.step] || q.step;
  return Math.max(0, stages[q.kind].indexOf(step));
}
const title = (q: Task) =>
  q.state === "failed"
    ? t("failed")
    : q.state === "cancelled"
      ? t("cancelled")
      : q.disk?.error
        ? t("notSaved")
        : q.state === "done"
          ? t(
              q.kind === "download"
                ? "downloadDone"
                : q.kind === "open"
                  ? "ready"
                  : q.kind === "render"
                    ? "renderDone"
                    : "finished",
            )
          : t(
              q.kind === "download"
                ? "download"
                : q.kind === "open"
                  ? "opening"
                  : q.kind === "render"
                    ? "renderTitle"
                    : "start",
            );
function Progress({ q }: { q: Task }) {
  const i = index(q),
    run = q.state === "running",
    render = q.kind === "render",
    steps = stages[q.kind];
  const Icon =
    q.state === "failed" || q.disk?.error
      ? CircleAlert
      : !run
        ? CheckCircle2
        : render
          ? Clapperboard
          : q.kind === "open"
            ? FolderOpen
            : Sparkles;
  const percent = q.percent;
  const active = run ? t(q.step === "render" ? "rendering" : q.step) : title(q);
  const metric =
    percent != null
      ? percent + "%"
      : run && q.step !== "cancelling"
        ? i + 1 + " / " + steps.length
        : "";
  const timing =
    q.total && (q.step === "render" || q.step === "transcribe")
      ? clock((q.frame || 0) / (render ? 30 : 1)) +
        " / " +
        clock(q.total / (render ? 30 : 1))
      : "";
  return (
    <div className="cc-progress" data-state={q.state}>
      <div className="cc-progress-name">
        <div>
          <Icon />
        </div>
        <section>
          <strong>{title(q)}</strong>
          <small>{q.name}</small>
          {q.preset && (
            <small>
              {t("choosePreset")} · {presetLabel(q.preset)}
            </small>
          )}
        </section>
      </div>
      {run && (
        <>
          <div className="cc-line">
            <strong>{active}</strong>
            <b>{metric}</b>
          </div>
          <div
            className="cc-meter"
            role="progressbar"
            aria-label={active}
            aria-valuenow={percent ?? undefined}
          >
            <i
              style={percent === null ? undefined : { width: percent + "%" }}
            />
          </div>
          <div className="cc-line cc-timing">
            <span>{timing}</span>
            <span>{t("elapsedTime", { n: clock(q.elapsed) })}</span>
          </div>
          {render && percent !== null && percent > 0 && percent < 100 && (
            <small>
              {t("remaining", {
                n: clock(Math.ceil((q.elapsed * (100 - percent)) / percent)),
              })}
            </small>
          )}
          {q.kind === "edit" && (
            <ol>
              {steps.map((s, n) => (
                <li
                  key={s}
                  className={n === i ? "current" : n < i ? "past" : ""}
                >
                  {n < i ? (
                    <CheckCircle2 />
                  ) : n === i ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Circle />
                  )}
                  <span>
                    {t(
                      n === 3
                        ? "step3"
                        : n === 5 && q.step === "results"
                          ? "results"
                          : s,
                    )}
                  </span>
                </li>
              ))}
            </ol>
          )}
          {q.kind === "open" && <p>{t("previewOnly")}</p>}
        </>
      )}
      {q.file && <p>{q.path || q.file}</p>}
      {q.state === "cancelled" && <p>{t("cancelledTask")}</p>}
      {(q.error || q.disk?.error) && (
        <p role="alert">{errorText(q.error || q.disk?.error)}</p>
      )}
      {q.state === "done" && q.kind === "edit" && !q.disk?.error && (
        <p>
          {q.disk?.linked
            ? q.disk.dirty
              ? t("waitSave", { key: keys.save })
              : t("ending")
            : t("saveLocal")}
        </p>
      )}
      {q.state === "done" && q.kind === "open" && (
        <p>
          {t("locked")} {t("editReady")}
        </p>
      )}
    </div>
  );
}
export function TaskPanel({
  tasks,
  job,
  choose,
  review,
  restartEdit,
}: {
  tasks: TaskController;
  job: string;
  choose: () => void;
  review: () => void;
  restartEdit?: Command;
}) {
  const retry =
    tasks.task?.kind === "edit"
      ? tasks.task.job === job
        ? restartEdit
        : undefined
      : tasks.retry
        ? { run: tasks.retry, disabled: false }
        : undefined;
  const q = tasks.task,
    active = q?.state === "running",
    Icon = active
      ? LoaderCircle
      : q?.state === "failed" || q?.disk?.error
        ? CircleAlert
        : q?.state === "done"
          ? CheckCircle2
          : ListChecks;
  const label = q
    ? active
      ? (q.kind === "render" ? t("renderTitle") : t(q.step)) +
        (q.percent == null
          ? " · " + (index(q) + 1) + "/" + stages[q.kind].length
          : " " + q.percent + "%")
      : title(q)
    : t("tasks");
  return (
    <Popover.Root open={tasks.open} onOpenChange={tasks.show}>
      <Popover.Trigger
        className="cc-task"
        data-active={!!active}
        title={label}
        aria-label={t("tasks")}
      >
        <Icon className={active ? "spin" : ""} />
        <span>{label}</span>
        {active && <ChevronDown />}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end"
          collisionPadding={10}
          sideOffset={9}
          className="cc-panel cc-pop"
        >
          <div className="cc-panelhead">
            <h2>{t("tasks")}</h2>
            <Popover.Close aria-label={t("closeTask")}>
              <Minus />
            </Popover.Close>
          </div>
          {q ? (
            <Progress q={q} />
          ) : (
            <div className="cc-progress">
              <strong>{t("none")}</strong>
              <p>{t("taskDesc")}</p>
            </div>
          )}
          <div className="cc-actions">
            {!q && (
              <button className="primary" onClick={choose}>
                {t("open")}
              </button>
            )}
            {active && (
              <>
                <button
                  className="cc-stop"
                  disabled={!q.cancellable}
                  onClick={tasks.cancel}
                >
                  {t("stop")}
                </button>
                <Popover.Close className="primary">{t("fold")}</Popover.Close>
              </>
            )}
            {q && !active && (
              <>
                <Popover.Close>{t("close")}</Popover.Close>
                {q.state === "done" && q.kind === "render" && (
                  <>
                    <button
                      onClick={() =>
                        request("/" + q.job + "/reveal", {
                          target: "video",
                        }).catch((e) => tasks.fail(errorText(e)))
                      }
                    >
                      {osText("showFile")}
                    </button>
                    <a
                      target="_blank"
                      rel="noreferrer"
                      className="cc-link"
                      href={"/" + q.job + "/rendered"}
                    >
                      {t("openVideo")}
                    </a>
                  </>
                )}
                {q.state === "done" && q.kind === "edit" && job === q.job && (
                  <button
                    className="primary"
                    onClick={() => {
                      tasks.show(false);
                      review();
                    }}
                  >
                    {t("history")}
                  </button>
                )}
                {q.state === "done" &&
                  q.job &&
                  job !== q.job &&
                  q.kind !== "render" && (
                    <a className="cc-link" href={"/?job=" + q.job}>
                      {t("goEdit")}
                    </a>
                  )}
                {(q.state === "failed" || q.state === "cancelled") && retry && (
                  <button
                    className="primary"
                    disabled={retry.disabled}
                    onClick={retry.run}
                  >
                    {t("retry")}
                  </button>
                )}
              </>
            )}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
