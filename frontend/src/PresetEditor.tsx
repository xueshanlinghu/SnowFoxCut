import { PresetSelect } from "./PresetSelect";
import { useState } from "react";
import { CopyPlus, RotateCcw, Trash2 } from "lucide-react";
import { txt as t } from "./i18n";
import { type Catalog, type Config, type Values } from "./settings";
const groups = [
  [
    "timingGroup",
    [
      ["clause", "clause"],
      ["sentence", "sentence"],
      ["leading", "leading"],
      ["trailing", "trailing"],
    ],
  ],
  [
    "detectGroup",
    [
      ["pause", "pauseThreshold"],
      ["restart", "restartThreshold"],
      ["paragraph", "paragraphThreshold"],
    ],
  ],
  [
    "retakeGroup",
    [
      ["retake_extra_frames", "extraFrames"],
      ["retake_tight_extra_frames", "tightFrames"],
    ],
  ],
  [
    "listenGroup",
    [
      ["priority", "flagSeconds"],
      ["audition", "around"],
    ],
  ],
] as const;
export function PresetEditor({
  catalog,
  submit,
}: {
  catalog: Catalog;
  submit: (v: Config) => void;
}) {
  const { presets, config, limits } = catalog;
  const [custom, setCustom] = useState(config.custom);
  const [active, activate] = useState(config.active);
  const profiles = { ...presets, ...custom };
  const [draft, set] = useState<Values>(profiles[active]);
  const [copy, setCopy] = useState(false),
    [name, rename] = useState("");
  const changed = Object.keys(limits).some(
    (k) => draft[k] !== profiles[active][k],
  );
  const builtIn = Object.hasOwn(presets, active);
  const creating = copy || (changed && builtIn);
  const label = (key: string) => (Object.hasOwn(presets, key) ? t(key) : key);
  const invalid =
    creating &&
    (!name.trim() ||
      name.trim() in profiles ||
      Object.keys(profiles).some((k) => label(k) === name.trim()));
  function choose(key: string) {
    if ((changed || copy) && !confirm(t("switchWarning"))) return;
    activate(key);
    set(profiles[key]);
    setCopy(false);
    rename("");
  }
  function remove() {
    if (!confirm(t("deleteQuestion", { name: active }))) return;
    const next = { ...custom };
    delete next[active];
    setCustom(next);
    activate("screen");
    set(presets.screen);
    setCopy(false);
    rename("");
  }
  return (
    <div className="pref-content">
      <div className="pref-row">
        <label htmlFor="preset">{t("choosePreset")}</label>
        <PresetSelect
          id="preset"
          value={active}
          onChange={choose}
          presets={presets}
          custom={custom}
        />
        <button
          type="button"
          className="pref-link"
          title={t("newPreset")}
          onClick={() => setCopy(true)}
        >
          <CopyPlus />
          {t("newPreset")}
        </button>
        {!builtIn && (
          <button
            type="button"
            aria-label={t("removePreset")}
            title={t("removePreset")}
            onClick={remove}
          >
            <Trash2 />
          </button>
        )}
      </div>
      {creating && (
        <div className="pref-create">
          <label>
            {t("profileName")}
            <input
              id="custom-name"
              required
              maxLength={40}
              placeholder={t("newName")}
              value={name}
              onChange={(e) => rename(e.target.value)}
            />
          </label>
          <small>
            {name && invalid
              ? t("duplicateName")
              : builtIn
                ? t("changedPreset")
                : ""}
          </small>
        </div>
      )}
      {groups.map(([title, items]) => (
        <section key={title} className="pref-section">
          <h3>{t(title)}</h3>
          <div className="pref-grid">
            {items.map(([key, text]) => {
              const [min, max, places] = limits[key];
              return (
                <label className="pref-field" key={key}>
                  <span>{t(text)}</span>
                  <span className="pref-number">
                    <input
                      aria-label={t(text)}
                      type="number"
                      name={key}
                      title={min + " – " + max}
                      min={min}
                      max={max}
                      step={10 ** -places}
                      value={Number.isNaN(draft[key]) ? "" : draft[key]}
                      required
                      onChange={(e) =>
                        set({ ...draft, [key]: e.target.valueAsNumber })
                      }
                    />
                    <small>{t(key.endsWith("frames") ? "帧" : "秒")}</small>
                  </span>
                </label>
              );
            })}
          </div>
          {title === "listenGroup" && <small>{t("thresholdHint")}</small>}
          {title === "detectGroup" && <small>{t("detectorHint")}</small>}
        </section>
      ))}
      <p className="pref-info">{t("presetHint")}</p>
      <div className="cc-actions">
        <button
          type="button"
          className="pref-reset"
          onClick={() => {
            set(profiles[active]);
            setCopy(false);
            rename("");
          }}
        >
          <RotateCcw />
          {t("restorePreset")}
        </button>
        <button
          type="submit"
          className="primary"
          disabled={invalid && !!name.trim()}
          onClick={(e) => {
            if (!e.currentTarget.form?.reportValidity() || invalid) {
              document.getElementById("custom-name")?.focus();
              return;
            }
            const key = creating ? name.trim() : active;
            submit({
              ...config,
              active: key,
              custom:
                creating || !builtIn ? { ...custom, [key]: draft } : custom,
            });
          }}
        >
          {t("saveSettings")}
        </button>
      </div>
    </div>
  );
}
