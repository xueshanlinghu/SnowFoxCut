// 10 ms RMS samples are already aligned to the imported project. Use peaks at
// overview zoom and interpolate between samples only when zoomed into speech.
export function peak(wave: number[], start: number, end: number) {
  if (!wave.length || end <= start) return 0;
  const lo = Math.max(0, Math.floor(start)),
    hi = Math.min(wave.length, Math.ceil(end));
  if (lo >= hi) return 0;
  let db = -100;
  if (end - start < 1) {
    const pos = Math.max(0, (start + end) / 2 - 0.5),
      i = Math.floor(pos);
    const a = wave[i] ?? wave[lo];
    db = a + ((wave[i + 1] ?? a) - a) * (pos - i);
  } else {
    let mean = 0;
    for (let i = lo; i < hi; i++) {
      db = Math.max(db, wave[i]);
      mean += 10 ** (wave[i] / 20);
    }
    // Preserve transient peaks but keep quiet passages legible when zoomed out.
    db = 0.47 * db + 0.53 * 20 * Math.log10(mean / (hi - lo) + 1e-7);
  }
  return Math.min(1, Math.max(0, (db + 58) / 48) ** 1.65);
}
