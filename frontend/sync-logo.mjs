// GitHub renders the README illustration as a standalone SVG. Embed the
// same artwork Vite serves for the toolbar and browser tab.
import { readFileSync, writeFileSync } from "node:fs";

const source = new URL("../assets/brand/logo.svg", import.meta.url);
const target = new URL("../assets/readme/timeline.svg", import.meta.url);
const svg = readFileSync(source, "utf8").trim();
const banner = readFileSync(target, "utf8");
const slot = /<!-- logo:start -->[\s\S]*?<!-- logo:end -->/;
if (!slot.test(banner)) throw new Error("Missing README logo slot");
const logo = svg.replace(
  /<svg\b[^>]*>/,
  '<svg x="56" y="83" width="75" height="75" viewBox="0 0 100 100">',
);
const updated = banner.replace(slot, () =>
  ["<!-- logo:start -->", ...logo.split("\n"), "<!-- logo:end -->"].join(
    "\n    ",
  ),
);
if (updated !== banner) writeFileSync(target, updated);
