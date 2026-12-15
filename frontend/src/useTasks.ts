import { useEffect, useRef, useState } from "react";
import { request, type Disk } from "./model";
import { errorText } from "./i18n";
export type Task = {
  state: "running" | "done" | "failed" | "cancelled" | "idle";
  id: string;
  kind: "open" | "edit" | "render" | "download";
  job: string;
  name?: string;
  preset?: string;
  step: string;
  percent: number | null;
  elapsed: number;
  frame?: number;
  total?: number;
  cancellable: boolean;
  error?: string;
  file?: string;
  path?: string;
  disk?: Disk;
  revision?: number;
};
export function useTasks(onFinish: (t: Task) => void) {
  const [task, set] = useState<Task>(),
    [open, show] = useState(false),
    [issue, fail] = useState("");
  const seen = useRef(sessionStorage.getItem("snowfoxcut.task") || ""),
    pending = useRef(false),
    finish = useRef(onFinish),
    retry = useRef<() => void>(undefined);
  finish.current = onFinish;
  const [connecting, setConnecting] = useState(false);
  function accept(t: Task, submitted = false) {
    // Only the tab that requested an open should navigate on completion.
    if (submitted) {
      seen.current = t.id;
      sessionStorage.setItem("snowfoxcut.task", t.id);
    }
    const own = seen.current === t.id && !!t.id;
    if (t.state === "running" || own) set(t);
    else
      set((current) =>
        current?.state === "running"
          ? t.state === "idle"
            ? undefined
            : t
          : current,
      );
    if (t.state !== "running" || !own) {
      seen.current = "";
      sessionStorage.removeItem("snowfoxcut.task");
      if (own) {
        if (t.state === "done") {
          if (t.kind === "open") show(false);
          finish.current(t);
        }
        if (t.state === "failed" || t.disk?.error) show(true);
      } else if (t.state === "running") retry.current = undefined;
    }
  }
  async function submit(endpoint: string, body: object) {
    if (pending.current || task?.state === "running") {
      show(true);
      return;
    }
    // An edit must obtain fresh consent and a fresh project revision on every retry.
    retry.current = endpoint.endsWith("/review")
      ? undefined
      : () => void submit(endpoint, body);
    pending.current = true;
    setConnecting(true);
    fail("");
    try {
      const t = await request<Task>(endpoint, body);
      accept(t, true);
      show(t.kind !== "download" && !(t.kind === "open" && t.state === "done"));
    } catch (e) {
      fail(errorText(e));
    } finally {
      pending.current = false;
      setConnecting(false);
    }
  }
  useEffect(() => {
    let active = true,
      timer: number;
    async function poll() {
      let next = 3000;
      try {
        const seenAtRequest = seen.current;
        const opening =
          task?.kind === "open" &&
          task.state === "running" &&
          seenAtRequest === task.id;
        const t = await request<Task>(
          opening ? "/task?wait=" + task.id : "/task",
        );
        if (active && !pending.current && seenAtRequest === seen.current) {
          if (t.state === "running") next = opening ? 0 : 550;
          accept(t);
        }
      } catch (e) {
        if (active && seen.current) fail(errorText(e));
      }
      if (active) timer = window.setTimeout(poll, next);
    }
    poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [task?.id]);
  async function cancel() {
    if (task?.state === "running")
      try {
        accept(await request<Task>("/cancel", { id: task.id }));
      } catch (e) {
        fail(errorText(e));
      }
  }
  return {
    task,
    open,
    show,
    submit,
    cancel,
    retry: retry.current,
    busy: connecting || task?.state === "running",
    issue,
    fail,
  };
}
export type TaskController = ReturnType<typeof useTasks>;
