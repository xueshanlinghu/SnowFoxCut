import { useEffect, useRef } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Play,
  Pause,
  ListMusic,
  RotateCcw,
} from "lucide-react";
import { txt as t } from "./i18n";
import { pad, time, type Cut, type Sequence } from "./model";
import { limits, type Draft } from "./selectionReview";
export type Listen = "before" | "after" | "all" | "only";
export function DraftPanel({
  draft: d,
  seq,
  cuts,
  fps,
  focus,
  toggle,
  adjust,
  play,
  playing,
  reset,
}: {
  draft: Draft;
  seq: Sequence;
  cuts: Cut[];
  fps: number;
  focus: (i: number) => void;
  toggle: (i: number) => void;
  adjust: (side: "start" | "end", n: number) => void;
  play: (kind: Listen) => void;
  playing: Listen | null;
  reset: () => void;
}) {
  const c = d.items[d.index],
    bounds = limits(d, cuts, seq);
  const active = useRef<HTMLDivElement>(null);
  useEffect(() => {
    active.current?.scrollIntoView({ block: "nearest" });
  }, [d.index]);
  const enabled = d.items.filter((v) => v.enabled);
  return (
    <aside className="draftPanel">
      <div className="heading">
        <h2>{t("draftCuts")}</h2>
        <span className="count">
          {d.items.length} {t("项")}
        </span>
        <div className="grow" />
        <button
          className="draftAll"
          disabled={!enabled.length}
          onClick={() => play("all")}
        >
          {playing === "all" ? <Pause /> : <ListMusic />}
          {t(playing === "all" ? "stopDraft" : "playDraft")}
        </button>
      </div>
      {d.autoCount > 0 && (
        <div className="draftApplied">
          {t("directDone", { n: d.autoCount })}
        </div>
      )}
      <div className="draftList">
        {d.items.map((v, i) => (
          <div
            key={i}
            ref={d.index === i ? active : undefined}
            className="draftRow"
            data-selected={i === d.index}
          >
            <input
              aria-label={t("includeCut", { n: i + 1 })}
              type="checkbox"
              checked={v.enabled}
              onChange={() => toggle(i)}
            />
            <button onClick={() => focus(i)} aria-pressed={i === d.index}>
              <span>{pad(i + 1)}</span>
              <strong>{t(v.kind)}</strong>
              <time>{time(seq.output(v.start), fps)}</time>
              <span>{((v.end - v.start) / fps).toFixed(2)} s</span>
            </button>
          </div>
        ))}
      </div>
      <section className="draftDetails">
        <div className="subhead">
          <strong>
            {pad(d.index + 1)} · {t(c.kind)}
          </strong>
          <span className="count">
            {c.end - c.start} {t("帧")}
          </span>
          <div className="grow" />
          <button
            onClick={reset}
            title={t("resetEdges")}
            aria-label={t("resetEdges")}
          >
            <RotateCcw />
          </button>
        </div>
        <div className="draftWords">
          {c.text && c.text !== c.kind && <p>{c.text}</p>}
          {c.after && <p>{c.after}</p>}
          {c.note && (
            <details key={d.index}>
              <summary>{t("whyCut")}</summary>
              <p>{c.note}</p>
            </details>
          )}
        </div>
        <div className="bounds">
          {(["start", "end"] as const).map((side) => (
            <div key={side}>
              <small
                title={t(side === "start" ? "拖动选区起点" : "拖动选区终点")}
              >
                {t(side === "start" ? "入" : "出")}
              </small>
              {([-1, 1] as const).map((n) => (
                <span className="framePair" key={n}>
                  {n > 0 && <time>{time(seq.output(c[side]), fps)}</time>}
                  <button
                    aria-label={side + (n > 0 ? "+1" : "-1")}
                    title={t(n > 0 ? "延后一帧" : "提前一帧")}
                    disabled={
                      side === "start"
                        ? n < 0
                          ? c.start <= bounds.start
                          : c.start + 1 >= c.end
                        : n > 0
                          ? c.end >= bounds.end
                          : c.end - 1 <= c.start
                    }
                    onClick={() => adjust(side, n)}
                  >
                    {n < 0 ? <ChevronLeft /> : <ChevronRight />}
                  </button>
                </span>
              ))}
            </div>
          ))}
        </div>
        <div className="auditions">
          {(["before", "only", "after"] as const).map((k) => (
            <button
              key={k}
              onClick={() => play(k)}
              className={playing === k ? "chosen" : ""}
            >
              {playing === k ? <Pause /> : <Play />}
              {t(
                k === "before"
                  ? "playBefore"
                  : k === "only"
                    ? "playOnly"
                    : "playAfter",
              )}
            </button>
          ))}
        </div>
      </section>
    </aside>
  );
}
