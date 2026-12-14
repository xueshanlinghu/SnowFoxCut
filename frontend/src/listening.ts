import type { Cut, Row } from "./model.ts";

// Require sustained sound inside transcript rows. Whisper timing can stretch
// over an entire silent wait, and consecutive ASR windows can overlap.
export const longSpeechSeconds = 8;
export function speechIndex(
  rows: Row[],
  wave: number[],
  fps: number,
  threshold = longSpeechSeconds,
) {
  const prefix = new Uint32Array(wave.length + 1);
  for (const row of rows) {
    if (!/[\p{L}\p{N}]/u.test(row.text)) continue;
    const start = Math.max(0, Math.round(row.start * 100));
    const end = Math.min(wave.length, Math.round(row.end * 100));
    if (start < end) prefix.fill(1, start + 1, end + 1);
  }
  for (let i = 0; i < wave.length; i++)
    prefix[i + 1] = prefix[i] + (prefix[i + 1] && wave[i] >= -39 ? 1 : 0);
  const at = (frame: number) =>
    prefix[Math.min(wave.length, Math.max(0, Math.round((frame * 100) / fps)))];
  return (cut: Cut) => {
    if (!cut.enabled || cut.review || cut.end - cut.start < fps * threshold)
      return false;
    return at(cut.end) - at(cut.start) >= 100 * threshold;
  };
}
export function listeningCues(cuts: Cut[], isLong: (c: Cut) => boolean) {
  return cuts.map((c) => {
    const longSpeech = isLong(c);
    return { ...c, longSpeech, listen: !!c.listen || longSpeech };
  });
}
