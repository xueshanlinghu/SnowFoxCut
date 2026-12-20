import { useRef, useState } from "react";
import { Plus, Search, Trash2 } from "lucide-react";
import { txt as t } from "./i18n";
import type { Config } from "./settings";

type Entry = { id: number; term: string; variants: string };
const names = (value: string) =>
  value
    .split(/[,，、\n]/)
    .map((v) => v.trim())
    .filter(Boolean);

export function GlossaryEditor({
  config,
  submit,
}: {
  config: Config;
  submit: (next: Config) => void;
}) {
  const [rows, update] = useState<Entry[]>(() =>
    (config.glossary ?? []).map(({ term, aliases }, id) => ({
      id,
      term,
      variants: aliases.join("，"),
    })),
  );
  const nextId = useRef(rows.length);
  const [query, search] = useState("");
  const [editing, setEditing] = useState<number>();
  const needle = query.trim().toLowerCase();
  const visible = rows.filter(
    (r) =>
      r.id === editing ||
      [r.term, r.variants].some((value) =>
        value.toLowerCase().includes(needle),
      ),
  );
  const seen = new Map<string, number>();
  const conflicts = new Set<number>();
  for (const row of rows) {
    for (const word of [row.term, ...names(row.variants)]) {
      const key = word.trim().replace(/\s+/g, " ").toLowerCase();
      if (!key) continue;
      const owner = seen.get(key);
      if (owner !== undefined && owner !== row.id) {
        conflicts.add(owner);
        conflicts.add(row.id);
      }
      seen.set(key, row.id);
    }
  }
  const incomplete = rows.some((r) => !r.term.trim());
  function change(id: number, patch: Partial<Entry>) {
    setEditing(id);
    update((old) => old.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }
  function add() {
    const id = nextId.current++;
    update([{ id, term: "", variants: "" }, ...rows]);
    search("");
    requestAnimationFrame(() => document.getElementById("term-" + id)?.focus());
  }
  return (
    <div className="pref-content glossary">
      <div className="pref-row">
        <label className="term-search">
          <Search size={16} />
          <input
            type="search"
            value={query}
            onChange={(e) => {
              setEditing(undefined);
              search(e.target.value);
            }}
            placeholder={t("findTerm")}
            aria-label={t("findTerm")}
          />
        </label>
        <button className="pref-link" type="button" onClick={add}>
          <Plus size={16} />
          {t("addTerm")}
        </button>
      </div>
      <div className="term-list">
        <div className="term-line term-labels">
          <span>{t("termSpelling")}</span>
          <span>{t("termVariants")}</span>
        </div>
        {!visible.length && (
          <p className="term-empty">{t(needle ? "noMatch" : "noTerms")}</p>
        )}
        {visible.map((r, i) => (
          <div key={r.id} className="term-line">
            <input
              id={"term-" + r.id}
              aria-label={t("termSpelling") + " " + (i + 1)}
              value={r.term}
              placeholder={t("termSpelling")}
              maxLength={96}
              aria-invalid={conflicts.has(r.id)}
              onChange={(e) => change(r.id, { term: e.target.value })}
            />
            <input
              aria-label={t("termVariants") + " " + (i + 1)}
              placeholder={i === 0 ? t("termComma") : ""}
              value={r.variants}
              aria-invalid={conflicts.has(r.id)}
              onChange={(e) => change(r.id, { variants: e.target.value })}
            />
            <button
              type="button"
              aria-label={t("removeTerm") + " " + r.term}
              title={t("removeTerm")}
              onClick={() => update(rows.filter((item) => item.id !== r.id))}
            >
              <Trash2 size={15} />
            </button>
          </div>
        ))}
      </div>
      <div className="cc-actions">
        {conflicts.size > 0 ? (
          <small role="alert">{t("termConflict")}</small>
        ) : (
          <small>{t("termTotal", { count: rows.length })}</small>
        )}
        <button
          type="button"
          className="primary"
          disabled={incomplete || conflicts.size > 0}
          onClick={() =>
            submit({
              ...config,
              glossary: rows.map((r) => ({
                term: r.term.trim(),
                aliases: names(r.variants),
              })),
            })
          }
        >
          {t("saveSettings")}
        </button>
      </div>
    </div>
  );
}
