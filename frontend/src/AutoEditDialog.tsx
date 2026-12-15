import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useRef, useState } from "react";
import { Sparkles, X } from "lucide-react";
import { txt as t, errorText } from "./i18n";
import { request, type Disk } from "./model";
import type { Catalog } from "./settings";
import { PresetSelect } from "./PresetSelect";
import "./autoEdit.css";

type Props = {
  projectName: string;
  disk: Disk;
  auto: boolean;
  disabled: boolean;
  cancel: () => void;
  confirm: (preset: string, settingsRevision: number) => Promise<void>;
};

export function AutoEditDialog({
  projectName,
  disk,
  auto,
  disabled,
  cancel,
  confirm,
}: Props) {
  const cancelButton = useRef<HTMLButtonElement>(null);
  const submitting = useRef(false);
  const [pending, setPending] = useState(false);
  const [snapshot, setSnapshot] = useState<Catalog>();
  const [selected, select] = useState("");
  const [error, fail] = useState("");
  const [attempt, refresh] = useState(0);
  // Pin the settings shown to the user. Changes in another tab must not silently
  // substitute a different preset or model between preview and confirmation.
  useEffect(() => {
    let live = true;
    fail("");
    request<Catalog>("/settings")
      .then((data) => {
        if (!live) return;
        select(data.config.active);
        setSnapshot(data);
      })
      .catch((e) => {
        if (live) fail(errorText(e));
      });
    return () => {
      live = false;
    };
  }, [attempt]);
  const values =
    snapshot?.presets[selected] ?? snapshot?.config.custom[selected];
  const blocked = disabled || pending || !snapshot || !values;
  async function submit() {
    if (blocked || submitting.current) return;
    submitting.current = true;
    setPending(true);
    try {
      await confirm(selected, snapshot.config.revision);
    } catch (e) {
      submitting.current = false;
      setPending(false);
      fail(errorText(e));
    }
  }
  const saveMode = !disk.linked
    ? "confirmLocal"
    : auto
      ? "confirmWrite"
      : "confirmManual";
  return (
    <Dialog.Root
      open
      onOpenChange={(v) => {
        if (!v && !submitting.current) cancel();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="shade cc-shade" />
        <Dialog.Content
          className="cc-modal edit-confirm"
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            cancelButton.current?.focus();
          }}
        >
          <div className="cc-panelhead">
            <Dialog.Title>
              <Sparkles />
              {t("confirmEditTitle")}
            </Dialog.Title>
            <Dialog.Close disabled={pending} aria-label={t("close")}>
              <X />
            </Dialog.Close>
          </div>
          <div className="cc-body">
            <h3>{projectName}</h3>

            <section>
              {snapshot && values ? (
                <div className="edit-preset">
                  <label htmlFor="run-preset">{t("thisPreset")}</label>
                  <PresetSelect
                    id="run-preset"
                    value={selected}
                    onChange={select}
                    presets={snapshot.presets}
                    custom={snapshot.config.custom}
                    disabled={pending}
                  />
                </div>
              ) : !error ? (
                <p role="status">{t("working")}</p>
              ) : (
                <button onClick={() => refresh((n) => n + 1)}>
                  {t("retry")}
                </button>
              )}
            </section>
            <Dialog.Description asChild>
              <div className="edit-impact">
                <p>{t(saveMode)}</p>
                <p>{t("confirmEditRisk")}</p>
              </div>
            </Dialog.Description>
            <details className="disclosure">
              <summary>
                {t(disk.linked ? "editBackupDetails" : "editDetails")}
              </summary>
              {values && <p>{t("presetSummary", values)}</p>}
              <p>{t("confirmTimeline")}</p>
              {disk.linked && <p>{t("ruleSave")}</p>}
            </details>
            {error && <p role="alert">{error}</p>}
          </div>
          <div className="cc-actions">
            <Dialog.Close ref={cancelButton} disabled={pending}>
              {t("cancel")}
            </Dialog.Close>
            <button className="primary" disabled={blocked} onClick={submit}>
              {t("confirmEditAction")}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
