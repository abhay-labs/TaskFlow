import type { ProjectReadExtended } from "@/types/stage3";

export type ProjectIconKey =
  | "layers"
  | "code"
  | "kanban"
  | "shield"
  | "briefcase"
  | "globe"
  | "rocket"
  | "cpu";

export type ProjectMethodology = "SCRUM" | "KANBAN" | "GENERAL";

export interface ProjectIconOption {
  key: ProjectIconKey;
  label: string;
  bgClass: string;
  textClass: string;
}

export const PROJECT_ICON_OPTIONS: ProjectIconOption[] = [
  {
    key: "layers",
    label: "Platform",
    bgClass: "bg-indigo-50 border-indigo-200 dark:bg-indigo-950/60 dark:border-indigo-800/70",
    textClass: "text-indigo-600 dark:text-indigo-300",
  },
  {
    key: "code",
    label: "Engineering",
    bgClass: "bg-blue-50 border-blue-200 dark:bg-blue-950/60 dark:border-blue-800/70",
    textClass: "text-blue-600 dark:text-blue-300",
  },
  {
    key: "kanban",
    label: "Delivery",
    bgClass: "bg-emerald-50 border-emerald-200 dark:bg-emerald-950/60 dark:border-emerald-800/70",
    textClass: "text-emerald-600 dark:text-emerald-300",
  },
  {
    key: "shield",
    label: "Security",
    bgClass: "bg-slate-100 border-slate-200 dark:bg-slate-800/80 dark:border-slate-700",
    textClass: "text-slate-700 dark:text-slate-200",
  },
  {
    key: "briefcase",
    label: "Operations",
    bgClass: "bg-amber-50 border-amber-200 dark:bg-amber-950/60 dark:border-amber-800/70",
    textClass: "text-amber-700 dark:text-amber-300",
  },
  {
    key: "globe",
    label: "Client Portal",
    bgClass: "bg-cyan-50 border-cyan-200 dark:bg-cyan-950/60 dark:border-cyan-800/70",
    textClass: "text-cyan-700 dark:text-cyan-300",
  },
  {
    key: "rocket",
    label: "Launch",
    bgClass: "bg-violet-50 border-violet-200 dark:bg-violet-950/60 dark:border-violet-800/70",
    textClass: "text-violet-700 dark:text-violet-300",
  },
  {
    key: "cpu",
    label: "Infrastructure",
    bgClass: "bg-zinc-100 border-zinc-200 dark:bg-zinc-800/80 dark:border-zinc-700",
    textClass: "text-zinc-700 dark:text-zinc-200",
  },
];

const ICON_PREF_PREFIX = "taskflow_project_icon:";
const RECENT_PREFIX = "taskflow_recent_projects:";

export function getSavedProjectIcon(projectId: string): ProjectIconKey | null {
  try {
    const val = window.localStorage.getItem(`${ICON_PREF_PREFIX}${projectId}`);
    if (val && PROJECT_ICON_OPTIONS.some((opt) => opt.key === val)) {
      return val as ProjectIconKey;
    }
  } catch {
    // Ignore storage errors
  }
  return null;
}

export function saveProjectIcon(projectId: string, iconKey: ProjectIconKey): void {
  try {
    window.localStorage.setItem(`${ICON_PREF_PREFIX}${projectId}`, iconKey);
  } catch {
    // Ignore storage errors
  }
}

export function resolveProjectIconOption(
  project: Pick<ProjectReadExtended, "id" | "key" | "category">,
  explicitKey?: ProjectIconKey | null,
): ProjectIconOption {
  const chosen = explicitKey ?? getSavedProjectIcon(project.id);
  if (chosen) {
    const found = PROJECT_ICON_OPTIONS.find((o) => o.key === chosen);
    if (found) return found;
  }
  switch (project.category) {
    case "OPERATIONS":
      return PROJECT_ICON_OPTIONS[4];
    case "CLIENT_DELIVERY":
      return PROJECT_ICON_OPTIONS[5];
    case "MARKETING":
      return PROJECT_ICON_OPTIONS[6];
    case "GENERAL":
      return PROJECT_ICON_OPTIONS[3];
    default: {
      const code = (project.key?.charCodeAt(0) ?? 0) % 4;
      return PROJECT_ICON_OPTIONS[code];
    }
  }
}

export function getRecentProjectIds(userId?: string | null, orgId?: string | null): string[] {
  if (!userId || !orgId) return [];
  try {
    const raw = window.localStorage.getItem(`${RECENT_PREFIX}${userId}:${orgId}`);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function recordRecentProject(
  userId: string | undefined | null,
  orgId: string | undefined | null,
  projectId: string,
): void {
  if (!userId || !orgId || !projectId) return;
  try {
    const existing = getRecentProjectIds(userId, orgId).filter((id) => id !== projectId);
    const updated = [projectId, ...existing].slice(0, 12);
    window.localStorage.setItem(`${RECENT_PREFIX}${userId}:${orgId}`, JSON.stringify(updated));
  } catch {
    // Ignore storage errors
  }
}

export function formatCategoryLabel(category?: string | null): string {
  switch (category) {
    case "SOFTWARE":
      return "Software";
    case "OPERATIONS":
      return "Operations";
    case "CLIENT_DELIVERY":
      return "Client Delivery";
    case "MARKETING":
      return "Marketing";
    case "GENERAL":
      return "General";
    default:
      return category ? category.replace(/_/g, " ") : "Software";
  }
}

export function formatProjectRoleLabel(role?: string | null): string {
  switch (role) {
    case "PROJECT_ADMIN":
      return "Project Admin";
    case "PROJECT_LEAD":
      return "Project Lead";
    case "DEVELOPER":
      return "Developer";
    case "VIEWER":
      return "Viewer";
    case "GUEST":
      return "External Guest";
    default:
      return role ?? "Member";
  }
}

export function formatRelativeTime(isoDate?: string | null): string {
  if (!isoDate) return "—";
  const ts = new Date(isoDate).getTime();
  if (Number.isNaN(ts)) return "—";
  const diffMs = Date.now() - ts;
  const mins = Math.floor(diffMs / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(isoDate).toLocaleDateString();
}
