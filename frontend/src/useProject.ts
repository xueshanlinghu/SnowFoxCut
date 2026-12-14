import { preferenceKey } from "./preferences";
import { useEffect, useState, useRef } from "react";
import { request, type Cut, type Data, type Disk } from "./model";
import { errorText, txt } from "./i18n";
const autosaveKey = preferenceKey("autosave");
type Receipt = { revision: number; disk: Disk };
export function useProject(
  job: string,
  data: Data,
  report: (message: string) => void,
) {
  const rev = useRef(data.plan.revision),
    queue = useRef(Promise.resolve()),
    failure = useRef(false),
    last = useRef(data.plan.cuts);
  const [disk, setDisk] = useState(data.disk),
    [saving, setSaving] = useState(false),
    [auto, setAuto] = useState(localStorage.getItem(autosaveKey) !== "off");
  const seq = useRef(0),
    writeOK = useRef(true);
  useEffect(() => {
    if (!saving && !failure.current) return;
    function warn(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [saving]);
  function enqueue(action: "save" | "write", cuts?: Cut[]) {
    const token = ++seq.current;
    setSaving(true);
    queue.current = queue.current.then(async () => {
      try {
        const reply = await request<Receipt>("/" + job + "/" + action, {
          revision: rev.current,
          cuts,
          autosave: auto,
        });
        rev.current = reply.revision;
        failure.current = false;
        writeOK.current = !reply.disk.error;
        setDisk(reply.disk);
        report(reply.disk.error ? errorText(reply.disk.error) : "");
      } catch (e) {
        failure.current = true;
        report(errorText(e));
      } finally {
        if (token === seq.current) setSaving(false);
      }
    });
    return queue.current;
  }
  function persist(cuts: Cut[]) {
    last.current = cuts;
    void enqueue("save", cuts);
  }
  async function write() {
    await queue.current;
    if (failure.current) await enqueue("save", last.current);
    if (!failure.current) await enqueue("write");
    return !failure.current && writeOK.current;
  }
  function toggleAuto() {
    const enabled = !auto;
    setAuto(enabled);
    localStorage.setItem(autosaveKey, enabled ? "on" : "off");
    if (enabled && disk.dirty) void write();
  }
  async function ready() {
    await queue.current;
    if (failure.current) throw Error(txt("请先保存工程"));
    return rev.current;
  }
  return {
    rev,
    queue,
    failure,
    disk,
    saving,
    auto,
    persist,
    write,
    toggleAuto,
    ready,
  };
}
