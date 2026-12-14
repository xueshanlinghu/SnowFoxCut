import { SettingsDialog } from "./SettingsDialog";
import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useRef, useState } from "react";
import {
  Check,
  CircleAlert,
  CircleCheck,
  File,
  FolderOpen,
  LoaderCircle,
  Sparkles,
  X,
  Languages,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { MenuBar, ProjectSwitch } from "./MenuBar";
import { TaskPanel } from "./TaskPanel";
import { keys, mac, platformName } from "./platform";
import { txt as t, osText, errorText, switchLanguage } from "./i18n";
import type { BarProps, Command } from "./desktopTypes";
import { request, time } from "./model";
import { version } from "../package.json";

function Logo() {
  return (
    <img src="/logo.svg" width="31" height="31" alt="" draggable={false} />
  );
}

export function Toolbar({
  project: p,
  job,
  jobs,
  tasks,
  commands,
  theme,
  setTheme,
  pause,
  duration,
  pending,
}: BarProps) {
  const { i18n } = useTranslation();
  const [recent, setRecent] = useState(false),
    [dialog, setDialog] = useState(""),
    [file, setFile] = useState(""),
    [working, setWorking] = useState(false);
  const after = useRef<() => void>(() => {});
  const disk = p?.disk,
    base = "/" + job + "/",
    busy = tasks.busy || !!p?.saving || working;
  const close = () => setDialog("");
  const modal = (name: string) => {
    pause();
    tasks.show(false);
    setRecent(false);
    setDialog(name);
  };
  const start = async (action: "render" | "reload", body: object = {}) => {
    if (!p) return;
    pause();
    close();
    try {
      const revision = await p.ready();
      await tasks.submit(base + action, {
        revision,
        autosave: p.auto,
        ...body,
      });
    } catch (e) {
      tasks.fail(errorText(e));
    }
  };
  async function transition(go: () => void) {
    if (tasks.busy) {
      tasks.show(true);
      return;
    }
    if (p?.saving) return;
    pause();
    setRecent(false);
    if (p) await p.queue.current;
    if (p?.failure.current) {
      tasks.fail(t("请先保存工程"));
      return;
    }
    if (p?.disk.dirty) {
      after.current = go;
      modal("unsavedTitle");
      return;
    }
    go();
  }
  function pick(folder = false) {
    void transition(() => void tasks.submit("/open", { folder }));
  }
  function switchTo(id: string) {
    if (id !== job)
      void transition(() => {
        location.href = "/?job=" + id;
      });
  }
  function reveal(target: string) {
    request(base + "reveal", { target }).catch((e) => tasks.fail(errorText(e)));
  }
  const actions: Record<string, Command> = {
    open: { run: () => pick(), disabled: busy },
    openFolder: { run: () => pick(true), disabled: busy },
    recent: { run: () => setRecent(true), disabled: busy },
    ...Object.fromEntries(
      ["language", "preferences", "keys", "agent", "about", "theme"].map(
        (name) => [name, { run: () => modal(name) }],
      ),
    ),
    tasks: { run: () => tasks.show(true) },
    ...commands,
  };
  if (p && disk)
    Object.assign(actions, {
      save: {
        run: () => (disk.linked ? void p.write() : modal("backup")),
        disabled: busy,
      },
      auto: { run: p.toggleAuto, checked: p.auto, disabled: busy },
      backup: { run: () => modal("backup") },
      finder: { run: () => reveal("project") },
      render: {
        run: () => {
          setFile(disk.name.replace(/\.tscproj$/i, "") + ".mp4");
          modal("render");
        },
        disabled: busy || pending > 0,
      },
    });
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        e.defaultPrevented ||
        e.isComposing ||
        document.querySelector('[role="dialog"],[role="menu"]') ||
        !(mac ? e.metaKey : e.ctrlKey)
      )
        return;
      const id =
        e.code === "KeyS"
          ? "save"
          : e.code === "KeyE" && e.shiftKey
            ? "render"
            : e.code === "Comma"
              ? "preferences"
              : "";
      if (id && actions[id]) {
        e.preventDefault();
        if (!actions[id].disabled && !e.repeat) actions[id].run();
      }
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  const status = p?.saving
    ? "saving"
    : disk?.error
      ? "notSaved"
      : p?.failure.current || disk?.dirty
        ? "unsaved"
        : !disk?.linked
          ? "saveLocal"
          : p?.auto
            ? "saved"
            : "off";
  const StatusIcon = p?.saving
    ? LoaderCircle
    : disk?.error
      ? CircleAlert
      : disk?.dirty
        ? File
        : CircleCheck;
  const lang = i18n.language;
  async function leave(discard: boolean) {
    if (!p) return;
    setWorking(true);
    try {
      if (discard) {
        await request(base + "discard", { revision: await p.ready() });
        await commands.refresh?.run();
      } else if (!(await p.write())) {
        modal("conflict");
        return;
      }
      close();
      after.current();
    } catch (e) {
      tasks.fail(errorText(e));
      close();
    } finally {
      setWorking(false);
    }
  }
  const settings = dialog === "preferences" || dialog === "agent";
  return (
    <>
      <header className="cc-header">
        <div className="brand">
          <Logo />
          SnowFoxCut
        </div>
        <i />
        <MenuBar actions={actions} />
        <ProjectSwitch
          open={recent}
          setOpen={setRecent}
          job={job}
          jobs={jobs}
          choose={() => pick()}
          switchTo={switchTo}
        />
        <div className="cc-right">
          {disk && (
            <button
              className="cc-status"
              data-warning={disk.dirty || !!disk.error}
              aria-label={t(status)}
              title={
                t(status) +
                " · " +
                (disk.linked
                  ? !p?.auto
                    ? t("manualDesc", { key: keys.save })
                    : disk.path
                  : t("localOnly"))
              }
              onClick={() =>
                disk.error
                  ? modal("conflict")
                  : disk.dirty || p?.failure.current
                    ? void p?.write()
                    : modal("backup")
              }
            >
              <StatusIcon className={p?.saving ? "spin" : ""} />
              <span>{t(status)}</span>
            </button>
          )}
          <TaskPanel
            tasks={tasks}
            job={job}
            choose={() => pick()}
            review={() => commands.history?.run()}
            restartEdit={actions.start}
          />
          {p && !(tasks.busy && tasks.task?.kind === "edit") && (
            <button
              className="primary cc-start"
              aria-haspopup="dialog"
              title={
                t("taskTip") +
                " " +
                (disk?.linked
                  ? p.auto
                    ? t("ruleSave")
                    : t("manualDesc", { key: keys.save })
                  : t("localOnly"))
              }
              disabled={actions.start?.disabled}
              onClick={actions.start?.run}
            >
              <Sparkles />
              {t("start")}
            </button>
          )}
        </div>
      </header>
      {tasks.issue && (
        <div role="alert" className="alert">
          {tasks.issue}
          <button aria-label={t("close")} onClick={() => tasks.fail("")}>
            <X />
          </button>
        </div>
      )}
      {settings && (
        <SettingsDialog name={dialog} close={close} job={job} tasks={tasks} />
      )}
      <Dialog.Root
        open={!!dialog && !settings}
        onOpenChange={(v) => {
          if (!v) close();
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="shade cc-shade" />
          <Dialog.Content className="cc-modal" aria-describedby={undefined}>
            <div className="cc-panelhead">
              <Dialog.Title>
                {t(
                  dialog === "backup"
                    ? "savedBackup"
                    : dialog === "render"
                      ? "renderTitle"
                      : dialog || "settings",
                )}
              </Dialog.Title>
              <Dialog.Close aria-label={t("close")}>
                <X />
              </Dialog.Close>
            </div>
            <div className="cc-body">
              {dialog === "language" && (
                <>
                  <p>{t("languageDesc")}</p>
                  {["zh-CN", "en"].map((l) => (
                    <button
                      key={l}
                      className="cc-lang"
                      aria-pressed={lang === l}
                      onClick={() => {
                        switchLanguage(l);
                        close();
                      }}
                    >
                      <Languages />
                      {l === "en" ? "English" : "简体中文"}
                      <small>
                        {l === "en" ? "EN" : "ZH-CN · " + t("default")}
                      </small>
                      {lang === l && <Check />}
                    </button>
                  ))}
                  <small>
                    {t("platform")} · {platformName}
                  </small>
                </>
              )}
              {dialog === "theme" &&
                ["system", "light", "dark"].map((key) => (
                  <button
                    className="cc-lang"
                    key={key}
                    aria-pressed={key === theme}
                    onClick={() => {
                      setTheme(key);
                      close();
                    }}
                  >
                    {t(key)}
                    {key === theme && <Check />}
                  </button>
                ))}
              {dialog === "about" && (
                <>
                  <div className="brand">
                    <Logo />
                    SnowFoxCut
                  </div>
                  {[
                    [t("appVersion"), version],
                    [t("author"), "雪山凌狐"],
                    [t("platform"), platformName],
                    [t("language"), lang === "en" ? "English" : "简体中文"],
                  ].map(([k, v]) => (
                    <div className="cc-pair" key={k}>
                      <span>{k}</span>
                      <strong>{v}</strong>
                    </div>
                  ))}
                </>
              )}
              {dialog === "keys" &&
                Object.entries(keys).map(([k, v]) => (
                  <div key={k} className="cc-pair">
                    {t(k)}
                    <kbd>
                      {v}
                      {k === "play" ? " / " + t("shortcut") : ""}
                    </kbd>
                  </div>
                ))}

              {dialog === "backup" &&
                disk &&
                (disk.linked ? (
                  <>
                    <div className="cc-box">
                      <b>{t("currentFile")}</b>
                      {disk.path}
                    </div>
                    <div className="cc-box">
                      <b>{t("original")}</b>
                      {disk.backup || t("createFirst")}
                    </div>
                    <p>{t("oneBackup")}</p>
                    {disk.backup && (
                      <button onClick={() => reveal("backup")}>
                        <FolderOpen />
                        {osText("showFile")}
                      </button>
                    )}
                  </>
                ) : (
                  <p>{t("localOnly")}</p>
                ))}
              {dialog === "conflict" && (
                <>
                  <p>
                    {errorText(disk?.error || "工程已在外部更改，已暂停保存")}
                  </p>
                  <p>{t("conflictText")}</p>
                  <div className="cc-box">{disk?.path}</div>
                </>
              )}
              {dialog === "unsavedTitle" && (
                <>
                  <p>{t("unsavedDesc")}</p>
                  <p>{t("discardText")}</p>
                </>
              )}
              {dialog === "render" && (
                <>
                  <p>{t("renderDesc")}</p>
                  <label className="cc-input">
                    {t("name")}
                    <input
                      value={file}
                      onChange={(e) => setFile(e.target.value)}
                    />
                  </label>
                  <div className="cc-pair">
                    {t("duration")}
                    <strong>{time(duration, 30)}</strong>
                  </div>
                  <p>
                    {t("choosePath")} {t("snapshot")}
                  </p>
                </>
              )}
            </div>
            <div className="cc-actions">
              {dialog === "unsavedTitle" && (
                <button
                  className="cc-stop"
                  disabled={working}
                  onClick={() => leave(true)}
                >
                  {t("discard")}
                </button>
              )}
              <Dialog.Close>
                {t(
                  ["render", "unsavedTitle", "conflict"].includes(dialog)
                    ? "cancel"
                    : "close",
                )}
              </Dialog.Close>
              {dialog === "render" && (
                <button
                  className="primary"
                  disabled={busy || !file.trim() || /[\\/]/.test(file)}
                  onClick={() => start("render", { name: file })}
                >
                  {t("renderGo")}
                </button>
              )}
              {dialog === "unsavedTitle" && (
                <button
                  className="primary"
                  disabled={working}
                  onClick={() => leave(false)}
                >
                  {t("saveGo")}
                </button>
              )}
              {dialog === "conflict" && (
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => start("reload")}
                >
                  {t("reload")}
                </button>
              )}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}
