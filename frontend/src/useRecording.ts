import { useRef, useState } from "react";
import { mediaBase, recordingPosition, type RecordingMap } from "./recording";
import { setPlaybackSpeed } from "./playback";

// Two surfaces keep the current picture visible while the next recording seeks.
// The project audio clock remains continuous and is never replaced at a seam.
export function useRecording(
  root: string,
  map: RecordingMap | undefined,
  fps: number,
  multi: boolean,
) {
  const primary = useRef<HTMLVideoElement>(null);
  const secondary = useRef<HTMLVideoElement>(null);
  const video = useRef<HTMLVideoElement | null>(null);
  const [picture, setPicture] = useState({ slot: 0, frame: 0 });
  const [second, setSecond] = useState(false);
  const active = second ? secondary : primary;
  function standby() {
    return video.current === primary.current
      ? secondary.current
      : primary.current;
  }
  function source(slot: number, src: string) {
    return multi ? mediaBase(root, slot, true) + "video" : src;
  }
  function show(raw: number, src: string) {
    const pos = recordingPosition(map, raw);
    const target = source(pos.slot, src);
    const previous = video.current;
    const v = previous ?? primary.current!;
    let next = v;
    if (v.getAttribute("src") !== target) {
      if (multi && previous) {
        previous.pause();
        next = standby()!;
      }
      if (next.getAttribute("src") !== target) next.src = target;
    }
    video.current = next;
    setSecond(next === secondary.current);
    if (map) setPicture(pos);
    return { v: next, changed: previous !== next, pos: pos.frame };
  }
  function prime(raw: number) {
    if (!multi) return;
    const v = standby();
    const pos = recordingPosition(map, raw);
    const src = source(pos.slot, "");
    if (!v || video.current?.getAttribute("src") === src) return;
    if (v.getAttribute("src") !== src) v.src = src;
    v.muted = true;
    v.currentTime = pos.frame / fps;
  }
  function locate(raw: number, src: string, speed: number, muted: boolean) {
    const { v, pos } = show(raw, src);
    v.currentTime = pos / fps;
    setPlaybackSpeed(v, Math.max(1, speed));
    v.muted = multi || muted;
    return v;
  }
  function follow(
    raw: number,
    src: string,
    speed: number,
    onError: () => void,
  ) {
    const { v, pos, changed } = show(raw, src);
    if (changed) {
      v.muted = true;
      setPlaybackSpeed(v, Math.max(speed, 1));
    }
    if (
      (!v.seeking || changed) &&
      (speed < 0 || Math.abs(v.currentTime * fps - pos) > (changed ? 0.5 : 1.8))
    ) {
      v.currentTime = pos / fps;
    }
    if (changed && speed > 0)
      void v.play().catch((e) => {
        if (video.current === v && e.name !== "AbortError") onError();
      });
  }
  return {
    primary,
    secondary,
    video,
    active,
    second,
    picture,
    locate,
    prime,
    follow,
  };
}
