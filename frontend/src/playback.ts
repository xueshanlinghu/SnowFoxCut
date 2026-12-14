import type { Sequence } from "./model.ts";

export type Span = [number, number];

// Translate the requested portion of the edited timeline into retained source frames.
export function playbackSpans(
  seq: Sequence,
  start: number,
  end: number,
): Span[] {
  const spans: Span[] = [];
  for (const clip of seq.clips) {
    const left = Math.max(start, clip.at);
    const right = Math.min(end, clip.at + clip.length);
    if (left < right)
      spans.push([clip.from + left - clip.at, clip.from + right - clip.at]);
  }
  return spans;
}

// /audio is FFmpeg's mono PCM WAV. Keep its sample format and metadata, and
// splice byte ranges without resampling. HTMLAudioElement can then preserve pitch.
export function spliceAudio(
  recording: ArrayBuffer,
  fps: number,
  spans: Span[],
) {
  const view = new DataView(recording);
  if (view.getUint32(0) !== 0x52494646 || view.getUint32(8) !== 0x57415645)
    throw Error("无效的 WAV 录音");
  let hz = 0,
    stride = 0;
  for (let offset = 12; offset + 8 <= view.byteLength;) {
    const tag = view.getUint32(offset);
    const size = view.getUint32(offset + 4, true);
    const start = offset + 8;
    if (start + size > view.byteLength) throw Error("录音数据不完整");
    if (tag === 0x666d7420 && size >= 16 && view.getUint16(start, true) === 1) {
      hz = view.getUint32(start + 4, true);
      stride = view.getUint16(start + 12, true);
    }
    if (tag === 0x64617461 && hz && stride) {
      const bytes = new Uint8Array(recording, start, size);
      const at = (frame: number) => Math.round((frame * hz) / fps) * stride;
      const parts = spans.map(([a, b]) => bytes.subarray(at(a), at(b)));
      const length = parts.reduce((n, part) => n + part.length, 0);
      if (!length) throw Error("没有可播放的音频");
      const header = recording.slice(0, start);
      const out = new DataView(header);
      out.setUint32(4, start + length - 8, true);
      out.setUint32(offset + 4, length, true);
      return new Blob([header, ...parts], { type: "audio/wav" });
    }
    offset = start + size + (size % 2);
  }
  throw Error("找不到 PCM 音轨");
}

export function setPlaybackSpeed(media: HTMLMediaElement, speed: number) {
  media.preservesPitch = true;
  media.playbackRate = speed;
}
