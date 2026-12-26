import type { Job } from "./model.ts";

export const recentLimit = 12;

// The API returns all revisions, newest first. Keep old links and explicit
// version searches working without filling either recent list with duplicates.
export function recentProjects(jobs: Job[], currentId: string, query = "") {
  const term = query.trim().toLowerCase();
  if (term) {
    return jobs
      .filter((j) =>
        [j.name, j.path].some((value) => value?.toLowerCase().includes(term)),
      )
      .slice(0, recentLimit);
  }
  const current = jobs.find((j) => j.id === currentId);
  const result: Job[] = [];
  const seen = new Set<string>();
  for (const job of current ? [current, ...jobs] : jobs) {
    const key = job.path || job.id;
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(job);
    if (result.length === recentLimit) break;
  }
  return result;
}
