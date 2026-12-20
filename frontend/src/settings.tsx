import {
  createContext,
  useContext,
  useState,
  useEffect,
  type ReactNode,
} from "react";
import { request } from "./model";
import { errorText } from "./i18n";

export type Values = Record<string, number>;
export type Agent = { provider: "codex"; model: string; effort: string };
export type Config = {
  revision: number;
  active: string;
  custom: Record<string, Values>;
  agent: Agent;
  transcriber: string;
  glossary: { term: string; aliases: string[] }[];
};
export type Catalog = {
  config: Config;
  presets: Record<string, Values>;
  limits: Record<string, [number, number, number]>;
  efforts: string[];
  recommendedTranscriber: string;
};
type Store = {
  catalog?: Catalog;
  problem: string;
  reload: () => void;
  update: (config: Config) => Promise<void>;
};
const context = createContext<Store | null>(null);
export function SettingsProvider({ children }: { children: ReactNode }) {
  const [catalog, set] = useState<Catalog>(),
    [problem, report] = useState("");
  function reload() {
    report("");
    request<Catalog>("/settings")
      .then((next) =>
        set((prev) =>
          prev && prev.config.revision > next.config.revision ? prev : next,
        ),
      )
      .catch((e) => report(errorText(e)));
  }
  useEffect(() => {
    reload();
    window.addEventListener("focus", reload);
    return () => window.removeEventListener("focus", reload);
  }, []);
  async function update(draft: Config) {
    const config = await request<Config>("/settings", draft);
    set((prev) => prev && { ...prev, config });
  }
  return (
    <context.Provider value={{ catalog, problem, reload, update }}>
      {children}
    </context.Provider>
  );
}
export function useSettings() {
  return useContext(context)!;
}
export function useTiming() {
  const { catalog } = useSettings();
  if (!catalog) return { priority: 8, audition: 3 };
  const { active, custom } = catalog.config;
  return custom[active] ?? catalog.presets[active];
}
