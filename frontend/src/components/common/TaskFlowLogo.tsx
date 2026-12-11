import { GitBranch } from "lucide-react";

export function TaskFlowLogo() {
  return (
    <div className="flex items-center gap-2.5">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 text-white shadow-sm">
        <GitBranch className="h-4 w-4" />
      </div>
      <div>
        <span className="text-base font-bold tracking-tight">TaskFlow</span>
        <span className="ml-2 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary">
          STAGE 1
        </span>
      </div>
    </div>
  );
}
