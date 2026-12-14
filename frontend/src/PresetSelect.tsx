import { txt as t } from "./i18n";
import type { Catalog, Config } from "./settings";

const builtins = new Set(["screen", "speech", "demo", "interview"]);
export function presetLabel(name: string) {
  return builtins.has(name) ? t(name) : name;
}

export function PresetSelect({
  id,
  presets,
  custom,
  value,
  onChange,
  disabled,
}: {
  id: string;
  presets: Catalog["presets"];
  custom: Config["custom"];
  value: string;
  onChange: (name: string) => void;
  disabled?: boolean;
}) {
  return (
    <select
      id={id}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
    >
      <optgroup label={t("factoryPresets")}>
        {Object.keys(presets).map((k) => (
          <option key={k} value={k}>
            {t(k)}
          </option>
        ))}
      </optgroup>
      {!!Object.keys(custom).length && (
        <optgroup label={t("customPresets")}>
          {Object.keys(custom).map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </optgroup>
      )}
    </select>
  );
}
