import {
  Headphones,
  Pause,
  Play,
  SkipBack,
  SkipForward,
  X,
} from "lucide-react";
import { txt as t } from "./i18n";
type Props = {
  position: number | null;
  count: number;
  seconds: number;
  playing: boolean;
  toggle: () => void;
  move: (n: number) => void;
  stop: () => void;
};
export function PlaylistControls({
  position,
  count,
  seconds,
  playing,
  toggle,
  move,
  stop,
}: Props) {
  if (!count) return null;
  if (position === null)
    return (
      <button
        className="listen-all"
        title={t("listenStart", { seconds })}
        onClick={toggle}
      >
        <Headphones />
        {t("continuous")}
      </button>
    );
  return (
    <div className="listen-controls">
      <span aria-live="polite">
        {position + 1} / {count}
      </span>
      <button
        disabled={!position}
        aria-label={t("prevListen")}
        title={t("prevListen")}
        onClick={() => move(-1)}
      >
        <SkipBack />
      </button>
      <button
        className="listen-toggle"
        aria-label={t(playing ? "pauseListening" : "resumeListening")}
        title={t(playing ? "pauseListening" : "resumeListening")}
        onClick={toggle}
      >
        {playing ? <Pause /> : <Play />}
      </button>
      <button
        disabled={position + 1 >= count}
        aria-label={t("nextListen")}
        title={t("nextListen")}
        onClick={() => move(1)}
      >
        <SkipForward />
      </button>
      <button
        aria-label={t("stopListening")}
        title={t("stopListening")}
        onClick={stop}
      >
        <X />
      </button>
    </div>
  );
}
