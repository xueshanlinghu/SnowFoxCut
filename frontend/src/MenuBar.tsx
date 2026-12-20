import * as Menu from "@radix-ui/react-menubar";
import * as Pop from "@radix-ui/react-popover";
import { useState } from "react";
import {
  BookOpen,
  FolderOpen,
  Clock3,
  Save,
  FileCheck2,
  FileClock,
  Clapperboard,
  Folder,
  Undo2,
  Redo2,
  Scissors,
  History,
  Play,
  Rewind,
  FastForward,
  StepBack,
  StepForward,
  SkipBack,
  SkipForward,
  Sparkles,
  AudioLines,
  Headphones,
  ListChecks,
  Maximize2,
  PanelRight,
  Sun,
  Languages,
  SlidersHorizontal,
  Keyboard,
  Info,
  Check,
  Menu as Burger,
  ChevronRight,
  ChevronDown,
  Search,
  Files,
  type LucideIcon,
} from "lucide-react";
import { txt as t, osText } from "./i18n";
import { keys } from "./platform";
import type { Command } from "./desktopTypes";
import type { Job } from "./model";
const menus: Record<string, ([string, LucideIcon] | null)[]> = {
  file: [
    ["open", FolderOpen],
    ["openFolder", Folder],
    ["recent", Clock3],
    null,
    ["save", Save],
    ["auto", FileCheck2],
    ["backup", FileClock],
    null,
    ["render", Clapperboard],
    ["finder", Folder],
  ],
  edit: [
    ["undo", Undo2],
    ["redo", Redo2],
    null,
    ["cut", Scissors],
    ["log", History],
    ["restore", Clock3],
  ],
  playback: [
    ["play", Play],
    ["rewind", Rewind],
    ["forward", FastForward],
    null,
    ["previous", StepBack],
    ["next", StepForward],
    ["prevCut", SkipBack],
    ["nextCut", SkipForward],
  ],
  ai: [
    ["start", Sparkles],
    ["range", AudioLines],
    null,
    ["listen", Headphones],
    ["continuous", Play],
    ["history", History],
  ],
  view: [
    ["tasks", ListChecks],
    ["fit", Maximize2],
    ["sidebar", PanelRight],
    null,
    ["theme", Sun],
  ],
  settings: [
    ["language", Languages],
    null,
    ["preferences", SlidersHorizontal],
    ["agent", Sparkles],
    ["glossary", BookOpen],
  ],
  help: [
    ["keys", Keyboard],
    ["about", Info],
  ],
};
export function MenuBar({ actions }: { actions: Record<string, Command> }) {
  function items(group: string) {
    return menus[group].map((row, i) => {
      if (!row) return <Menu.Separator key={i} className="cc-rule" />;
      const [id, Icon] = row,
        command = actions[id];
      const props = {
        className: "cc-choice",
        "data-command": id,
        disabled: !command || command.disabled,
        onSelect: () => window.setTimeout(() => command?.run(), 0),
      };
      const text = (
        <>
          <Icon />
          <span>{id === "finder" ? osText(id) : t(id)}</span>
        </>
      );
      return command?.checked !== undefined ? (
        <Menu.CheckboxItem key={id} {...props} checked={command.checked}>
          {text}
          <Menu.ItemIndicator>
            <Check />
          </Menu.ItemIndicator>
        </Menu.CheckboxItem>
      ) : (
        <Menu.Item key={id} {...props}>
          {text}
          <kbd>
            {id === "range" && command?.disabled
              ? t("selectOnTrack")
              : keys[id]}
          </kbd>
        </Menu.Item>
      );
    });
  }
  const groups = Object.keys(menus);
  return (
    <Menu.Root className="cc-menu" aria-label={t("menu")}>
      {groups.map((g) => (
        <Menu.Menu key={g}>
          <Menu.Trigger className="cc-trigger" data-group={g}>
            {t(g)}
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Content
              align="start"
              className="cc-pop cc-dropdown"
              sideOffset={6}
              collisionPadding={8}
              loop
            >
              {items(g)}
            </Menu.Content>
          </Menu.Portal>
        </Menu.Menu>
      ))}
      <Menu.Menu>
        <Menu.Trigger className="cc-burger" aria-label={t("menu")}>
          <Burger />
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Content
            align="start"
            className="cc-pop cc-dropdown cc-mini"
            sideOffset={6}
            collisionPadding={8}
          >
            {groups.map((g) => (
              <Menu.Sub key={g}>
                <Menu.SubTrigger className="cc-choice">
                  {t(g)}
                  <ChevronRight />
                </Menu.SubTrigger>
                <Menu.Portal>
                  <Menu.SubContent
                    className="cc-pop cc-dropdown"
                    collisionPadding={6}
                  >
                    {items(g)}
                  </Menu.SubContent>
                </Menu.Portal>
              </Menu.Sub>
            ))}
          </Menu.Content>
        </Menu.Portal>
      </Menu.Menu>
    </Menu.Root>
  );
}
export function ProjectSwitch({
  open,
  setOpen,
  job,
  jobs,
  choose,
  switchTo,
}: {
  open: boolean;
  setOpen: (x: boolean) => void;
  job: string;
  jobs: Job[];
  choose: () => void;
  switchTo: (x: string) => void;
}) {
  const [query, search] = useState("");
  const current = jobs.find((j) => j.id === job);
  const list = jobs.filter((j) =>
    (j.name + " " + (j.path || ""))
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  function name(j: Job) {
    const title = j.name
      .replace(/【[^】]+】/, "")
      .replace("SnowFoxCut-", "")
      .trim();
    const m = title.match(/^(\d+\.\d+(?: V\d+)?)(?:\s+|$)/);
    return (
      <>
        {m && <b>{m[1]}</b>}
        <span>{title.slice(m?.[0].length || 0)}</span>
      </>
    );
  }
  return (
    <div className="cc-center">
      <Pop.Root
        open={open}
        onOpenChange={(v) => {
          search("");
          setOpen(v);
        }}
      >
        <Pop.Trigger
          className="cc-project"
          title={current?.path || current?.name || t("switchProject")}
          aria-label={t("switchProject")}
        >
          {current ? name(current) : t("localProject")}
          <ChevronDown />
        </Pop.Trigger>
        <Pop.Portal>
          <Pop.Content
            className="cc-pop cc-projects"
            collisionPadding={10}
            sideOffset={8}
          >
            <label>
              <Search />
              <input
                value={query}
                autoFocus
                placeholder={t("search")}
                onChange={(e) => search(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && list.length) {
                    setOpen(false);
                    switchTo(list[0].id);
                  }
                }}
              />
            </label>
            <small>{t("recentLabel")}</small>
            <div className="cc-recent">
              {list.map((j) => (
                <button
                  className="cc-choice"
                  key={j.id}
                  title={j.path || j.name}
                  data-selected={j.id === job}
                  onClick={() => {
                    setOpen(false);
                    switchTo(j.id);
                  }}
                >
                  {name(j)}
                  {j.linked ? <Files /> : <small>{t("temp")}</small>}
                  {j.id === job && <Check />}
                </button>
              ))}
              {!list.length && <p>{t("noMatch")}</p>}
            </div>
            <hr />
            <button
              onClick={() => {
                setOpen(false);
                choose();
              }}
            >
              <FolderOpen />
              {t("open")}
            </button>
          </Pop.Content>
        </Pop.Portal>
      </Pop.Root>
    </div>
  );
}
