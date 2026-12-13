import {
  Briefcase,
  Code2,
  Cpu,
  Globe,
  Kanban,
  Layers,
  Rocket,
  Shield,
} from "lucide-react";
import type { ProjectReadExtended } from "@/types/stage3";
import {
  resolveProjectIconOption,
  type ProjectIconKey,
} from "@/utils/projectMeta";

const ICON_COMPONENT_MAP: Record<ProjectIconKey, React.ComponentType<{ className?: string }>> = {
  layers: Layers,
  code: Code2,
  kanban: Kanban,
  shield: Shield,
  briefcase: Briefcase,
  globe: Globe,
  rocket: Rocket,
  cpu: Cpu,
};

interface ProjectIconBadgeProps {
  project: Pick<ProjectReadExtended, "id" | "key" | "category">;
  iconKey?: ProjectIconKey | null;
  size?: "sm" | "md" | "lg";
}

const SIZE_CLASSES: Record<"sm" | "md" | "lg", { box: string; icon: string }> = {
  sm: { box: "h-7 w-7 rounded-md", icon: "h-3.5 w-3.5" },
  md: { box: "h-9 w-9 rounded-lg", icon: "h-4 w-4" },
  lg: { box: "h-11 w-11 rounded-xl", icon: "h-5 w-5" },
};

export function ProjectIconBadge({ project, iconKey, size = "md" }: ProjectIconBadgeProps) {
  const opt = resolveProjectIconOption(project, iconKey);
  const Icon = ICON_COMPONENT_MAP[opt.key] ?? Layers;
  const dims = SIZE_CLASSES[size];

  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center border ${dims.box} ${opt.bgClass} ${opt.textClass}`}
      aria-hidden="true"
    >
      <Icon className={dims.icon} />
    </span>
  );
}
