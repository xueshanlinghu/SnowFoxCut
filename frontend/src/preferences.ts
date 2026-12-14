// Read existing browser preferences on the first visit after the rename.
// A newer preference always wins, especially when Auto Save is disabled.
export function preferenceKey(name: "locale" | "autosave") {
  const key = "snowfoxcut." + name;
  const legacy = "coursecut." + name;
  const value = localStorage.getItem(legacy);
  if (value !== null) {
    if (localStorage.getItem(key) === null) localStorage.setItem(key, value);
    localStorage.removeItem(legacy);
  }
  return key;
}
