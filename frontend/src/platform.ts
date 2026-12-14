export function platformOf(value: string, mobile = false) {
  if (mobile) return "other";
  return /Windows|^Win/i.test(value)
    ? "win"
    : /Mac|Darwin/i.test(value)
      ? "mac"
      : /Linux/i.test(value)
        ? "linux"
        : "other";
}
const nav = navigator as Navigator & { userAgentData?: { platform: string } };
export const platform = platformOf(
  nav.userAgentData?.platform || nav.platform || nav.userAgent,
  /iPad|iPhone|Android/i.test(nav.userAgent) ||
    (/Mac/.test(nav.platform) && nav.maxTouchPoints > 1),
);
export const platformName = {
  mac: "macOS",
  win: "Windows",
  linux: "Linux",
  other: "Other",
}[platform];
export const mac = platform === "mac",
  mod = mac ? "⌘" : "Ctrl+",
  shift = mac ? "⇧" : "Shift+";
export const keys: Record<string, string> = {
  save: mod + "S",
  render: mac ? "⇧⌘E" : "Ctrl+Shift+E",
  undo: mod + "Z",
  redo: mac ? "⇧⌘Z" : "Ctrl+Shift+Z",
  cut: mac ? "⌫" : "Backspace",
  play: "K",
  rewind: "J",
  forward: "L",
  previous: "←",
  next: "→",
  prevCut: shift + "←",
  nextCut: shift + "→",
  preferences: mod + ",",
};
