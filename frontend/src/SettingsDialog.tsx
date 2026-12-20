import * as Dialog from "@radix-ui/react-dialog";
import { useState } from "react";
import { X, SlidersHorizontal, Sparkles, BookOpen } from "lucide-react";
import { txt as t, errorText } from "./i18n";
import { type Config, useSettings } from "./settings";
import { GlossaryEditor } from "./GlossaryEditor";
import { AgentSettings } from "./AgentSettings";
import { PresetEditor } from "./PresetEditor";
import type { TaskController } from "./useTasks";
import "./settings.css";
export function SettingsDialog({
  name,
  close,
  job,
  tasks,
}: {
  name: string;
  close: () => void;
  job: string;
  tasks: TaskController;
}) {
  const { catalog, problem, reload, update } = useSettings();
  const [snapshot] = useState(catalog);
  const initial = snapshot || catalog;
  const [error, fail] = useState(""),
    [pending, wait] = useState(false);
  const agent = name === "agent";
  const glossary = name === "glossary";
  async function submit(data: Config) {
    wait(true);
    fail("");
    try {
      await update(data);
      close();
    } catch (e) {
      fail(errorText(e));
      wait(false);
      reload();
    }
  }
  return (
    <Dialog.Root
      open
      onOpenChange={(v) => {
        if (!v && !pending) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="shade cc-shade" />
        <Dialog.Content
          className="cc-modal pref-modal"
          aria-describedby={undefined}
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            document
              .querySelector<HTMLButtonElement>(
                ".pref-modal .cc-panelhead button",
              )
              ?.focus({ preventScroll: true });
          }}
        >
          <div className="cc-panelhead">
            <Dialog.Title>
              {glossary ? (
                <BookOpen />
              ) : agent ? (
                <Sparkles />
              ) : (
                <SlidersHorizontal />
              )}
              {t(name).replace(/…$/, "")}
            </Dialog.Title>
            <Dialog.Close aria-label={t("close")}>
              <X />
            </Dialog.Close>
          </div>
          {problem && !initial ? (
            <div className="cc-body">
              {problem}
              <button onClick={reload}>{t("retry")}</button>
            </div>
          ) : !initial ? (
            <p className="cc-body">{t("working")}</p>
          ) : (
            <form onSubmit={(e) => e.preventDefault()}>
              <fieldset disabled={pending}>
                {glossary ? (
                  <GlossaryEditor config={initial.config} submit={submit} />
                ) : agent ? (
                  <AgentSettings
                    catalog={initial}
                    {...{ submit, job, tasks }}
                  />
                ) : (
                  <PresetEditor catalog={initial} submit={submit} />
                )}
              </fieldset>
            </form>
          )}
          {error && (
            <p className="pref-error" role="alert">
              {error}
            </p>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
