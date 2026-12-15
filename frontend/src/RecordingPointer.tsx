import { useLayoutEffect, useState, type RefObject } from "react";
import { pointerAt, type PointerData } from "./recording.ts";

// Match object-fit:contain, including letterboxing in full screen. Pointer events
// have their own clock, so the cursor can move over an unchanged video frame.
export function RecordingPointer({
  data,
  video,
  url,
  frame,
}: {
  data: PointerData;
  video: RefObject<HTMLVideoElement | null>;
  url: string;
  frame: number;
}) {
  const [dimensions, setDimensions] = useState({
    width: 0,
    height: 0,
    scale: 0,
  });
  useLayoutEffect(() => {
    const el = video.current!;
    function update() {
      if (!el.videoWidth || !el.videoHeight) return;
      const scale = Math.min(
        el.clientWidth / el.videoWidth,
        el.clientHeight / el.videoHeight,
      );
      setDimensions({
        width: el.videoWidth * scale,
        height: el.videoHeight * scale,
        scale,
      });
    }
    const observer = new ResizeObserver(update);
    observer.observe(el);
    el.addEventListener("loadedmetadata", update);
    update();
    return () => {
      observer.disconnect();
      el.removeEventListener("loadedmetadata", update);
    };
  }, [video]);
  const position = pointerAt(data, frame);
  const { width, height, scale } = dimensions;
  if (!position || !scale) return null;
  const [, sprite, x, y] = position;
  return (
    <div
      aria-hidden="true"
      className="recording-overlay"
      style={{ width, height }}
    >
      <div
        style={{
          width: data.size,
          height: data.size,
          transform: "scale(" + scale + ")",
          transformOrigin: "top left",
          left: x * scale,
          top: y * scale,
          position: "absolute",
          backgroundImage: 'url("' + url + 'pointer")',
          backgroundPosition: -sprite + "px 0",
          backgroundRepeat: "no-repeat",
        }}
      />
    </div>
  );
}
