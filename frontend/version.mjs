// VERSION is authoritative. Sync npm's own fields without touching dependencies.
import { readFileSync, writeFileSync } from "node:fs";

const version = readFileSync(
  new URL("../VERSION", import.meta.url),
  "utf8",
).trim();
if (!/^(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}$/.test(version)) {
  throw new Error(
    "VERSION must contain a three-part version (major.minor.patch)",
  );
}
for (const filename of ["package.json", "package-lock.json"]) {
  const url = new URL(filename, import.meta.url);
  const pkg = JSON.parse(readFileSync(url, "utf8"));
  const fields = filename === "package.json" ? [pkg] : [pkg, pkg.packages[""]];
  if (fields.every((field) => field.version === version)) continue;
  for (const field of fields) field.version = version;
  writeFileSync(url, JSON.stringify(pkg, null, 1) + "\n");
}
