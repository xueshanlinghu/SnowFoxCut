import { preferenceKey } from "./preferences";
import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import { labels } from "./menuStrings";
import { platform } from "./platform";
import { editorStrings, summaries } from "./editorStrings";

const localeKey = preferenceKey("locale");
const other: Record<string, string[]> = {
  openFolder: ["打开工程文件夹…", "Open project folder…"],
  switchProject: ["切换工程或版本", "Switch project or version"],
  intro: [
    "打开工程后会沿用已有切点。点击「自动剪辑」后才开始分析。",
    "Your existing cuts are kept. Choose Auto edit to start analysis.",
  ],
  none: ["暂无后台任务", "No background tasks"],
  working: ["处理中", "Working"],
  finished: ["已完成", "Done"],
  failed: ["任务未完成", "Task failed"],
  cancelledTask: [
    "任务已取消，未写入新结果。",
    "Cancelled. No new result was written.",
  ],
  locked: [
    "沿用 Camtasia 已有切点，已删内容不参与分析。",
    "Existing Camtasia cuts are kept. Removed material is excluded.",
  ],
  temp: ["本地版本", "Local version"],
  localOnly: [
    "这是旧版工作副本，修改只保存在工作台。要原位保存，请从「文件」打开对应的 Camtasia 工程。",
    "This local copy only saves to the workspace. Open its Camtasia project from File to save in place.",
  ],
  manualSave: [
    "更改暂存在工作台，按 {{key}} 写入工程。",
    "Edits are staged in the workspace. Press {{key}} to write the project.",
  ],
  conflictText: [
    "工作台保留了当前改动。请检查工程和原录。重新载入将打开磁盘上的时间线。",
    "Your draft is kept. Check the project and recordings. Reload opens the timeline on disk.",
  ],
  originalBackup: ["查看原始备份", "View original backup"],
  discardText: [
    "当前改动还没有写入工程。放弃后会恢复上次保存的时间线。",
    "Your edits have not been written to the project. Discarding restores the last saved timeline.",
  ],
  saveGo: ["保存并继续", "Save and continue"],
  reviewOpen: ["复核记录", "Review history"],
  audioCheck: [
    "自动剪辑将使用已配置的剪辑 Agent。仅发送保留内容的转写、时间和音量特征，音视频留在本机。",
    "Auto edit uses your configured Editing Agent. Only transcripts, timings and audio metrics are shared. Media stays on this device.",
  ],
  rereview: ["再次复核当前时间线", "Review the current timeline again"],
  noHistory: ["当前工程还没有复核记录。", "No reviews for this project yet."],
  languageDesc: [
    "切换后立即生效。浏览器会记住你的选择，工程名、录屏和转写原文保持不变。",
    "Changes apply immediately in this browser. Project names, recordings and transcripts stay unchanged.",
  ],
  settingHint: [
    "此设置已预留，后续版本开放。",
    "This setting is planned for a later release.",
  ],
  localProject: ["打开本地工程", "Open local project"],
  noProject: [
    "打开 Camtasia 工程开始剪辑",
    "Open a Camtasia project to start editing",
  ],
  openReady: [
    "已载入工程，原有切点已保留。",
    "Project loaded with existing cuts.",
  ],
  sourceCount: ["{{n}} 份录屏", "Recordings · {{n}}"],
  editReady: [
    "点击右上角「自动剪辑」分析当前时间线。",
    "Select Auto edit to analyze the current timeline.",
  ],
  lockLabel: ["原有切点", "Original cuts"],
  previewOnly: [
    "只生成预览缓存，不改写原工程。",
    "Preparing a preview cache. Your project is unchanged.",
  ],
  choosePath: [
    "下一步选择保存位置。",
    "Choose the destination in the next step.",
  ],
  renderGo: ["选择位置并渲染", "Choose location and render"],
  openVideo: ["播放视频", "Play video"],
  hidePanel: ["隐藏复核栏", "Hide review panel"],
  light: ["浅色", "Light"],
  dark: ["深色", "Dark"],
  system: ["跟随系统", "System"],
  taskTip: [
    "仅对保留内容自动剪辑，使用剪辑 Agent 额度。",
    "Auto edit uses your Editing Agent quota for retained content.",
  ],
  ruleSave: [
    "首次写入前在原目录备份，后续只更新同名工程。",
    "The original is backed up once. Later saves update only the project file.",
  ],
  errorRetry: ["重试", "Retry"],
  resetQuestion: [
    "恢复初始剪辑？此操作可撤销。",
    "Restore the initial timeline? You can undo this.",
  ],
  agentUse: [
    "转写和时间信息会发送给剪辑 Agent，可能消耗服务额度。原始音视频留在本机。",
    "Transcripts and timing information will be sent to your Editing Agent and may use your quota. Media stays local.",
  ],
  jobChanged: ["工程有未保存的改动", "Unsaved project changes"],
  emptyListen: ["当前没有建议试听的剪口", "No flagged cuts"],
  prepare: ["准备任务", "Preparing"],
  picker: ["等待选择文件", "Choose a file"],
  inspect: ["读取工程与录屏", "Reading project and media"],
  timeline: ["核对已有切点", "Checking existing cuts"],
  preview: ["准备预览", "Preparing preview"],
  combine: ["拼接预览", "Joining previews"],
  wave: ["生成波形", "Building waveform"],
  transcribe: ["转写保留片段", "Transcribing retained clips"],
  detect: ["检测停顿与重录", "Detecting pauses and retakes"],
  analyze: ["分析时间线", "Analyzing timeline"],
  paragraph: ["核对整段重录", "Reviewing long retakes"],
  scan: ["剪辑 Agent 初审", "Editing Agent review"],
  audit: ["复查语义和补录", "Reviewing transitions"],
  verify: ["校验剪后口播", "Checking speech"],
  join: ["剪辑 Agent 核对接缝", "Verifying joins"],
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
const dict = { ...labels, ...other, ...summaries };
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
