import type { useTasks } from "./useTasks";
import type { useProject } from "./useProject";
import type { Job } from "./model";
export type Command = {
  run: () => void;
  disabled?: boolean;
  checked?: boolean;
};
export type BarProps = {
  job: string;
  jobs: Job[];
  switchJob: (id: string) => void;
  project?: ReturnType<typeof useProject>;
  tasks: ReturnType<typeof useTasks>;
  commands: Record<string, Command>;
  theme: string;
  setTheme: (name: string) => void;
  pause: () => void;
  duration: number;
  pending: number;
};
