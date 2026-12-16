import { preferenceKey } from "./preferences";
import i18n from "i18next";
import { settingsStrings } from "./settingsStrings";
import { initReactI18next } from "react-i18next";
import { labels } from "./menuStrings";
import { platform } from "./platform";
import { editorStrings, summaries } from "./editorStrings";

const localeKey = preferenceKey("locale");
const other: Record<string, string[]> = {
  openFolder: ["打开工程文件夹…", "Open project folder…"],
  switchProject: ["切换工程或版本", "Switch project or version"],
  none: ["暂无后台任务", "No background tasks"],
  working: ["处理中", "Working"],
  finished: ["已完成", "Done"],
  failed: ["任务未完成", "Task failed"],
  temp: ["本地版本", "Local version"],
  localOnly: [
    "此副本仅保存在工作台。要写回原工程，请从「文件」打开它。",
    "This copy is saved locally. Open the original from File to save in place.",
  ],
  conflictText: [
    "改动已暂存。重新载入将打开磁盘上的版本。",
    "Your draft is kept. Reload opens the version on disk.",
  ],
  originalBackup: ["查看原始备份", "View original backup"],
  discardText: [
    "放弃改动将恢复上次保存的时间线。",
    "Discarding restores the last saved timeline.",
  ],
  saveGo: ["保存并继续", "Save and continue"],
  noHistory: ["暂无复核记录", "No review history"],
  localProject: ["打开本地工程", "Open local project"],
  noProject: ["未打开工程", "No project open"],
  sourceCount: ["{{n}} 份录屏", "Recordings · {{n}}"],
  lockLabel: ["原有切点", "Original cuts"],
  renderGo: ["选择位置并渲染", "Choose location and render"],
  openVideo: ["播放视频", "Play video"],
  hidePanel: ["隐藏复核栏", "Hide review panel"],
  light: ["浅色", "Light"],
  dark: ["深色", "Dark"],
  system: ["跟随系统", "System"],
  taskTip: ["选择本次预设并确认剪辑", "Choose a preset and confirm"],
  ruleSave: [
    "首次写入前自动备份，后续保存沿用这份备份。",
    "The first save creates a backup. Later saves keep it.",
  ],
  errorRetry: ["重试", "Retry"],
  resetQuestion: [
    "恢复初始剪辑？此操作可撤销。",
    "Restore the initial timeline? You can undo this.",
  ],
  jobChanged: ["工程有未保存的改动", "Unsaved project changes"],
  emptyListen: ["当前没有建议试听的剪口", "No flagged cuts"],
  prepare: ["准备任务", "Preparing"],
  picker: ["等待选择文件", "Choose a file"],
  inspect: ["读取工程与录屏", "Reading project and media"],
  timeline: ["核对已有切点", "Checking existing cuts"],
  preview: ["准备预览", "Preparing preview"],
  wave: ["生成波形", "Building waveform"],
  display: ["准备时间线", "Preparing timeline"],
  loadingThumbs: ["加载缩略图", "Loading thumbnails"],
  pointerError: ["鼠标指针加载失败", "Could not load the recorded pointer"],
  thumbnailError: ["缩略图加载失败", "Could not load thumbnails"],
  waveError: ["波形加载失败", "Could not load waveform"],
  displayTimeout: ["时间线加载超时", "Timeline loading timed out"],
  wavePending: ["加载中", "Loading"],
  transcribe: ["转写保留片段", "Transcribing retained clips"],
  detect: ["检测停顿与重录", "Detecting pauses and retakes"],
  analyze: ["分析时间线", "Analyzing timeline"],
  paragraph: ["核对整段重录", "Reviewing long retakes"],
  scan: ["剪辑 Agent 初审", "Editing Agent review"],
  audit: ["复查语义和补录", "Reviewing transitions"],
  verify: ["校验剪后口播", "Checking speech"],
  join: ["剪辑 Agent 核对接缝", "Verifying joins"],
  repair: ["复核缩小后的重录范围", "Checking shorter retake cuts"],
  saving: ["保存工程", "Saving project"],
  results: ["更新剪辑结果", "Updating timeline"],
  validate: ["校验渲染结果", "Checking video"],
  cancelling: ["正在取消", "Cancelling"],
  opening: ["打开工程", "Opening project"],
  selection: ["选区复核", "Reviewing selection"],
  elapsedTime: ["已用 {{n}}", "Elapsed {{n}}"],
  saveLocal: ["工作台已保存", "Saved locally"],
  exportPending: ["请先确认待复核片段", "Resolve pending items first"],
  notSaved: ["写入失败", "Save failed"],
  openError: ["无法打开工程", "Could not open project"],
  folder: ["文件夹", "Folder"],
  closeTask: ["收起后台任务", "Minimize tasks"],
  goEdit: ["查看工程", "View project"],
  languageToggle: ["显示语言", "Language"],
};
const dict = { ...labels, ...other, ...summaries, ...settingsStrings };
const resources = Object.fromEntries(
  ["zh-CN", "en"].map((l, i) => [
    l,
    {
      translation: {
        ...Object.fromEntries(Object.values(labels).map((a) => [a[0], a[i]])),
        ...Object.fromEntries(Object.entries(dict).map(([k, a]) => [k, a[i]])),
        ...Object.fromEntries(
          Object.entries(editorStrings).map(([k, v]) => [k, i ? v : k]),
        ),
      },
    },
  ]),
);
i18n.use(initReactI18next).init({
  resources,
  lng: localStorage.getItem(localeKey) === "en" ? "en" : "zh-CN",
  fallbackLng: "zh-CN",
  initAsync: false,
  keySeparator: false,
  nsSeparator: false,
  interpolation: { escapeValue: false },
});
export const txt = (k: string, args: Record<string, string | number> = {}) =>
  String(i18n.t(k, { ...args, defaultValue: k }));
export const osText = (k: string) => txt(k + "_" + platform);
export function switchLanguage(locale: string) {
  localStorage.setItem(localeKey, locale);
  void i18n.changeLanguage(locale);
}
export function errorText(e: unknown) {
  const text = e instanceof Error ? e.message : String(e);
  return txt(
    text
      .replaceAll("Codex CLI", "剪辑 Agent")
      .replaceAll("Codex", "剪辑 Agent")
      .replaceAll("ChatGPT 套餐", "当前服务"),
  );
}
export default i18n;
