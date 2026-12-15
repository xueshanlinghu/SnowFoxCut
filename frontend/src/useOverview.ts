import { useEffect, useRef, useState } from "react";
import type { Tile } from "./overview";
export type Thumbnail = { sheet: ImageBitmap; index: number };

export function useOverview(
  job: string,
  tiles: Tile[],
  opening: boolean,
  allLoaded: boolean,
) {
  const cache = useRef(new Map<string, Thumbnail>());
  const sheets = useRef(new Set<ImageBitmap>());
  const [revision, changed] = useState(0);
  const [failure, setFailure] = useState("");
  const key = JSON.stringify(tiles);
  useEffect(() => {
    const images = cache.current,
      resources = sheets.current;
    function release() {
      for (const sheet of resources) sheet.close();
      images.clear();
      resources.clear();
    }
    if (allLoaded) release();
    return release;
  }, [job, allLoaded]);
  useEffect(() => {
    if (allLoaded || key === "[]") return;
    const ctrl = new AbortController();
    const list = (JSON.parse(key) as Tile[]).filter(
      ([slot, n]) => !cache.current.has(slot + "/" + n),
    );
    if (!list.length) return;
    async function load() {
      for (let i = 0; i < list.length; i += 128) {
        const batch = list.slice(i, i + 128);
        const response = await fetch("/" + job + "/overview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ tiles: batch }),
          signal: ctrl.signal,
        });
        if (!response.ok) throw Error();
        const image = await createImageBitmap(await response.blob());
        if (ctrl.signal.aborted) {
          image.close();
          return;
        }
        if (
          image.width !== 12 * 176 ||
          image.height !== Math.ceil(batch.length / 12) * 99
        ) {
          image.close();
          throw Error();
        }
        sheets.current.add(image);
        batch.forEach(([slot, n], index) =>
          cache.current.set(slot + "/" + n, { sheet: image, index }),
        );
        changed((old) => old + 1);
      }
    }
    const timer = window.setTimeout(
      () =>
        load().catch(() => {
          if (!ctrl.signal.aborted) setFailure(key);
        }),
      opening ? 0 : 95,
    );
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
  }, [job, key, opening, allLoaded]);
  const complete =
    tiles.length > 0 &&
    tiles.every(([slot, n]) => cache.current.has(slot + "/" + n));
  return { images: cache.current, complete, error: failure === key, revision };
}
