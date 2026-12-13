import { FormEvent, useEffect, useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FolderKanban,
  Kanban,
  Layers,
  Lock,
  ShieldCheck,
  Users,
} from "lucide-react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { OrganizationMemberRead } from "@/types/stage2";
import type { ProjectReadExtended } from "@/types/stage3";
import {
  PROJECT_ICON_OPTIONS,
  saveProjectIcon,
  type ProjectIconKey,
  type ProjectMethodology,
} from "@/utils/projectMeta";
import { ProjectIconBadge } from "@/components/common/ProjectIconBadge";

interface InitialMemberDraft {
  user_id: string;
  full_name: string;
  email: string;
  role: string;
}

interface CreateProjectWizardModalProps {
  open: boolean;
  orgId: string;
  existingProjects: ProjectReadExtended[];
  orgMembers: OrganizationMemberRead[];
  onClose: () => void;
  onCreated: (project: ProjectReadExtended) => void;
}

const STEPS = [
  { id: 1, label: "Details" },
  { id: 2, label: "Methodology" },
  { id: 3, label: "Access" },
  { id: 4, label: "Review" },
] as const;

const METHODOLOGY_CARDS: {
  value: ProjectMethodology;
  title: string;
  subtitle: string;
  description: string;
  badge: string;
}[] = [
  {
    value: "SCRUM",
    title: "Scrum",
    subtitle: "Sprint planning & velocity",
    description:
      "Creates a default Scrum board with prioritized Backlog, sprint creation, active sprint tracking, and burndown analytics.",
    badge: "Iterations",
  },
  {
    value: "KANBAN",
    title: "Kanban",
    subtitle: "Continuous flow & WIP warnings",
    description:
      "Creates a default Kanban board with status columns, drag-and-drop ranking, and soft work-in-progress limit alerts.",
    badge: "Continuous",
  },
  {
    value: "GENERAL",
    title: "General",
    subtitle: "Flexible issue tracking",
    description:
      "Initializes the project with default workflow states and issue navigator. Add Scrum or Kanban boards anytime later.",
    badge: "Flexible",
  },
];

function deriveKeyFromName(name: string): string {
  const words = name
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 0) return "";
  if (words.length === 1) {
    return words[0].replace(/^[^A-Z]+/, "").slice(0, 5);
  }
  const initials = words.map((w) => w[0]).join("").replace(/^[^A-Z]+/, "");
  return initials.slice(0, 6);
}

export function CreateProjectWizardModal({
  open,
  orgId,
  existingProjects,
  orgMembers,
  onClose,
  onCreated,
}: CreateProjectWizardModalProps) {
  const queryClient = useQueryClient();

  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [keyTouched, setKeyTouched] = useState(false);
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("SOFTWARE");
  const [iconKey, setIconKey] = useState<ProjectIconKey>("layers");
  const [startDate, setStartDate] = useState("");
  const [targetDate, setTargetDate] = useState("");

  const [methodology, setMethodology] = useState<ProjectMethodology>("SCRUM");
  const [visibility, setVisibility] = useState<"PRIVATE" | "ORGANIZATION">("PRIVATE");
  const [leadId, setLeadId] = useState("");
  const [initialMembers, setInitialMembers] = useState<InitialMemberDraft[]>([]);
  const [pickMemberId, setPickMemberId] = useState("");
  const [pickMemberRole, setPickMemberRole] = useState("DEVELOPER");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setStep(1);
    setName("");
    setKey("");
    setKeyTouched(false);
    setDescription("");
    setCategory("SOFTWARE");
    setIconKey("layers");
    setStartDate("");
    setTargetDate("");
    setMethodology("SCRUM");
    setVisibility("PRIVATE");
    setLeadId("");
    setInitialMembers([]);
    setPickMemberId("");
    setPickMemberRole("DEVELOPER");
    setErrorMsg(null);
  }, [open]);

  const normalizedKey = key.trim().toUpperCase();
  const keyValidFormat = /^[A-Z][A-Z0-9]{1,9}$/.test(normalizedKey);
  const keyDuplicate = useMemo(
    () => existingProjects.some((p) => p.key.toUpperCase() === normalizedKey),
    [existingProjects, normalizedKey],
  );
  const datesInvalid = Boolean(startDate && targetDate && targetDate < startDate);

  const internalMembers = useMemo(
    () => orgMembers.filter((m) => m.status === "ACTIVE" && m.role !== "GUEST"),
    [orgMembers],
  );

  const availableMembersToAdd = useMemo(
    () =>
      internalMembers.filter(
        (m) =>
          m.user_id !== leadId &&
          !initialMembers.some((draft) => draft.user_id === m.user_id),
      ),
    [internalMembers, leadId, initialMembers],
  );

  const createMutation = useMutation({
    mutationFn: async () => {
      const created = await stage3Api.createProject(orgId, {
        key: normalizedKey,
        name: name.trim(),
        description: description.trim() || undefined,
        category,
        visibility,
        lead_id: leadId || null,
        start_date: startDate || null,
        target_date: targetDate || null,
      });

      saveProjectIcon(created.id, iconKey);

      if (
        methodology !== "GENERAL" &&
        created.my_permissions.includes("project:manage_boards") &&
        typeof stage4Api?.createBoard === "function"
      ) {
        try {
          await stage4Api.createBoard(orgId, created.id, {
            name: methodology === "SCRUM" ? `${created.key} Scrum Board` : `${created.key} Kanban Board`,
            board_type: methodology,
            visibility: "PROJECT",
            is_default: true,
          });
        } catch {
          // Project already succeeded; board can still be created from Boards view
        }
      }

      if (
        initialMembers.length > 0 &&
        created.my_permissions.includes("project:manage_members") &&
        typeof taskflowApi?.addProjectMember === "function"
      ) {
        for (const m of initialMembers) {
          try {
            await taskflowApi.addProjectMember(orgId, created.id, {
              user_id: m.user_id,
              role: m.role,
            });
          } catch {
            // Continue adding remaining members; backend permissions dictate eligibility
          }
        }
      }

      return created;
    },
    onSuccess: (created) => {
      setErrorMsg(null);
      queryClient.invalidateQueries({ queryKey: ["org-projects", orgId] });
      queryClient.invalidateQueries({ queryKey: ["project-boards", orgId, created.id] });
      onCreated(created);
    },
    onError: (err) => {
      setErrorMsg(err instanceof ApiRequestError ? err.message : "Failed to create project.");
    },
  });

  function validateStep1(): string | null {
    if (name.trim().length < 2) {
      return "Project name must be at least 2 characters.";
    }
    if (!keyValidFormat) {
      return "Project key must be 2–10 uppercase letters or digits starting with a letter (e.g. ENG).";
    }
    if (keyDuplicate) {
      return `Project key "${normalizedKey}" already exists in this organization.`;
    }
    if (datesInvalid) {
      return "Target date cannot precede start date.";
    }
    return null;
  }

  function handleNext() {
    setErrorMsg(null);
    if (step === 1) {
      const err = validateStep1();
      if (err) {
        setErrorMsg(err);
        return;
      }
      setStep(2);
      return;
    }
    if (step === 2) {
      setStep(3);
      return;
    }
    if (step === 3) {
      setStep(4);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const err = validateStep1();
    if (err) {
      setErrorMsg(err);
      setStep(1);
      return;
    }
    setErrorMsg(null);
    createMutation.mutate();
  }

  function handleAddMemberDraft() {
    const member = internalMembers.find((m) => m.user_id === pickMemberId);
    if (!member) return;
    setInitialMembers((prev) => [
      ...prev,
      {
        user_id: member.user_id,
        full_name: member.full_name,
        email: member.email,
        role: pickMemberRole,
      },
    ]);
    setPickMemberId("");
  }

  const selectedLead = internalMembers.find((m) => m.user_id === leadId) ?? null;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Create Project"
      description="Configure project details, board methodology, and initial team access."
      maxWidthClass="max-w-2xl"
    >
      <form onSubmit={handleSubmit} className="space-y-5">
        {/* Stepper */}
        <nav aria-label="Create project steps" className="grid grid-cols-4 gap-2">
          {STEPS.map((s) => {
            const active = step === s.id;
            const completed = step > s.id;
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => {
                  if (s.id < step || !validateStep1()) {
                    setErrorMsg(null);
                    setStep(s.id);
                  }
                }}
                className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 text-left text-xs transition ${
                  active
                    ? "border-primary bg-primary/10 font-semibold text-primary"
                    : completed
                      ? "border-emerald-200 bg-emerald-50/70 text-emerald-700 dark:border-emerald-800/60 dark:bg-emerald-950/40 dark:text-emerald-300"
                      : "border-border bg-muted/40 text-muted-foreground hover:bg-muted"
                }`}
              >
                <span
                  className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ${
                    active
                      ? "bg-primary text-primary-foreground"
                      : completed
                        ? "bg-emerald-600 text-white"
                        : "bg-muted text-muted-foreground"
                  }`}
                >
                  {completed ? <Check className="h-3 w-3" /> : s.id}
                </span>
                <span className="truncate">{s.label}</span>
              </button>
            );
          })}
        </nav>

        {errorMsg && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* Step 1: Details */}
        {step === 1 && (
          <div className="space-y-4">
            <div className="grid gap-3.5 sm:grid-cols-3">
              <div className="sm:col-span-2">
                <label htmlFor="wizard-proj-name" className="mb-1 block text-xs font-medium text-foreground">
                  Project Name *
                </label>
                <Input
                  id="wizard-proj-name"
                  required
                  placeholder="Core Platform Engineering"
                  value={name}
                  onChange={(e) => {
                    const nextName = e.target.value;
                    setName(nextName);
                    if (!keyTouched) {
                      setKey(deriveKeyFromName(nextName));
                    }
                  }}
                />
              </div>
              <div>
                <label htmlFor="wizard-proj-key" className="mb-1 block text-xs font-medium text-foreground">
                  Project Key *
                </label>
                <Input
                  id="wizard-proj-key"
                  required
                  placeholder="ENG"
                  maxLength={10}
                  value={key}
                  onChange={(e) => {
                    setKeyTouched(true);
                    setKey(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""));
                  }}
                  className="font-mono uppercase"
                />
                {normalizedKey.length > 0 && (
                  <p
                    className={`mt-1 text-[11px] ${
                      !keyValidFormat || keyDuplicate ? "text-destructive" : "text-emerald-600 dark:text-emerald-400"
                    }`}
                  >
                    {!keyValidFormat
                      ? "2–10 chars, starts with A–Z"
                      : keyDuplicate
                        ? "Key already taken in organization"
                        : `Issue keys: ${normalizedKey}-1, ${normalizedKey}-2`}
                  </p>
                )}
              </div>
            </div>

            <div className="grid gap-3.5 sm:grid-cols-3">
              <div>
                <label htmlFor="wizard-proj-category" className="mb-1 block text-xs font-medium text-foreground">
                  Category
                </label>
                <Select
                  id="wizard-proj-category"
                  aria-label="Category"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                >
                  <option value="SOFTWARE">Software</option>
                  <option value="OPERATIONS">Operations</option>
                  <option value="CLIENT_DELIVERY">Client Delivery</option>
                  <option value="MARKETING">Marketing</option>
                  <option value="GENERAL">General</option>
                </Select>
              </div>
              <div>
                <label htmlFor="wizard-proj-start" className="mb-1 block text-xs font-medium text-foreground">
                  Start Date
                </label>
                <Input
                  id="wizard-proj-start"
                  type="date"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                />
              </div>
              <div>
                <label htmlFor="wizard-proj-target" className="mb-1 block text-xs font-medium text-foreground">
                  Target Date
                </label>
                <Input
                  id="wizard-proj-target"
                  type="date"
                  value={targetDate}
                  onChange={(e) => setTargetDate(e.target.value)}
                />
              </div>
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-foreground">Project Icon</label>
              <div className="grid grid-cols-4 gap-2 sm:grid-cols-8">
                {PROJECT_ICON_OPTIONS.map((opt) => (
                  <button
                    key={opt.key}
                    type="button"
                    onClick={() => setIconKey(opt.key)}
                    title={opt.label}
                    aria-label={`Select ${opt.label} icon`}
                    className={`flex flex-col items-center gap-1 rounded-lg border p-2 transition ${
                      iconKey === opt.key
                        ? "border-primary bg-primary/5 ring-1 ring-primary"
                        : "border-border bg-card hover:bg-muted/60"
                    }`}
                  >
                    <ProjectIconBadge
                      project={{ id: "draft", key: normalizedKey || "PRJ", category }}
                      iconKey={opt.key}
                      size="sm"
                    />
                    <span className="truncate text-[10px] text-muted-foreground">{opt.label}</span>
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label htmlFor="wizard-proj-desc" className="mb-1 block text-xs font-medium text-foreground">
                Description
              </label>
              <Textarea
                id="wizard-proj-desc"
                rows={3}
                placeholder="Scope, goals, and key deliverables for this project..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
          </div>
        )}

        {/* Step 2: Methodology */}
        {step === 2 && (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground">
              Choose how issues and workflows are organized. Selecting Scrum or Kanban automatically provisions your project&apos;s default board.
            </p>
            <div className="grid gap-3">
              {METHODOLOGY_CARDS.map((card) => {
                const selected = methodology === card.value;
                return (
                  <button
                    key={card.value}
                    type="button"
                    onClick={() => setMethodology(card.value)}
                    className={`flex items-start justify-between gap-3 rounded-xl border p-4 text-left transition ${
                      selected
                        ? "border-primary bg-primary/5 ring-1 ring-primary"
                        : "border-border bg-card hover:bg-muted/40"
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      <span
                        className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border ${
                          selected
                            ? "border-primary/30 bg-primary/10 text-primary"
                            : "border-border bg-muted text-muted-foreground"
                        }`}
                      >
                        {card.value === "SCRUM" ? (
                          <Layers className="h-4 w-4" />
                        ) : card.value === "KANBAN" ? (
                          <Kanban className="h-4 w-4" />
                        ) : (
                          <FolderKanban className="h-4 w-4" />
                        )}
                      </span>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-semibold text-foreground">{card.title}</span>
                          <Badge variant={selected ? "default" : "secondary"}>{card.badge}</Badge>
                        </div>
                        <p className="text-xs font-medium text-muted-foreground">{card.subtitle}</p>
                        <p className="mt-1 text-xs text-muted-foreground">{card.description}</p>
                      </div>
                    </div>
                    {selected && <CheckCircle2 className="h-4 w-4 shrink-0 text-primary" />}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Step 3: Access */}
        {step === 3 && (
          <div className="space-y-4">
            <div className="grid gap-3.5 sm:grid-cols-2">
              <div>
                <label htmlFor="wizard-proj-lead" className="mb-1 block text-xs font-medium text-foreground">
                  Project Lead
                </label>
                <Select
                  id="wizard-proj-lead"
                  aria-label="Project Lead"
                  value={leadId}
                  onChange={(e) => setLeadId(e.target.value)}
                >
                  <option value="">Creator (Default)</option>
                  {internalMembers.map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.full_name} ({m.role})
                    </option>
                  ))}
                </Select>
              </div>
              <div>
                <label htmlFor="wizard-proj-vis" className="mb-1 block text-xs font-medium text-foreground">
                  Access Visibility
                </label>
                <Select
                  id="wizard-proj-vis"
                  aria-label="Visibility"
                  value={visibility}
                  onChange={(e) => setVisibility(e.target.value as "PRIVATE" | "ORGANIZATION")}
                >
                  <option value="PRIVATE">Private (Explicit Project Members)</option>
                  <option value="ORGANIZATION">Organization (Internal Read-Only)</option>
                </Select>
              </div>
            </div>

            <div className="rounded-lg border border-border bg-muted/35 p-3 text-xs text-muted-foreground">
              <div className="flex items-center gap-1.5 font-medium text-foreground">
                <Lock className="h-3.5 w-3.5 text-primary" />
                Zero-Trust Access Boundary
              </div>
              <p className="mt-1">
                {visibility === "PRIVATE"
                  ? "Only explicitly assigned project members can access this project. Organization members are not granted automatic access."
                  : "Internal organization members get read-only viewer visibility. External guests remain strictly blocked unless invited."}
              </p>
            </div>

            <div className="space-y-2.5 border-t border-border pt-3">
              <label className="block text-xs font-medium text-foreground">
                Add Initial Team Members (Optional)
              </label>
              <div className="flex flex-wrap gap-2">
                <Select
                  aria-label="Select member to add"
                  value={pickMemberId}
                  onChange={(e) => setPickMemberId(e.target.value)}
                  className="min-w-[200px] flex-1"
                >
                  <option value="">Select organization member...</option>
                  {availableMembersToAdd.map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.full_name} ({m.email})
                    </option>
                  ))}
                </Select>
                <Select
                  aria-label="Assign initial project role"
                  value={pickMemberRole}
                  onChange={(e) => setPickMemberRole(e.target.value)}
                  className="w-40"
                >
                  <option value="DEVELOPER">Developer</option>
                  <option value="PROJECT_LEAD">Project Lead</option>
                  <option value="VIEWER">Viewer</option>
                  <option value="PROJECT_ADMIN">Project Admin</option>
                </Select>
                <Button
                  type="button"
                  variant="outline"
                  disabled={!pickMemberId}
                  onClick={handleAddMemberDraft}
                >
                  Add
                </Button>
              </div>

              {initialMembers.length > 0 && (
                <div className="space-y-1.5 pt-1">
                  {initialMembers.map((m) => (
                    <div
                      key={m.user_id}
                      className="flex items-center justify-between rounded-lg border border-border bg-card px-3 py-2 text-xs"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <Avatar name={m.full_name} size="xs" />
                        <span className="truncate font-medium text-foreground">{m.full_name}</span>
                        <span className="hidden truncate text-muted-foreground sm:inline">{m.email}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <Badge variant="secondary">{m.role}</Badge>
                        <button
                          type="button"
                          onClick={() =>
                            setInitialMembers((prev) => prev.filter((x) => x.user_id !== m.user_id))
                          }
                          className="text-xs font-medium text-destructive hover:underline"
                        >
                          Remove
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Step 4: Review */}
        {step === 4 && (
          <div className="space-y-4">
            <div className="rounded-xl border border-border bg-muted/30 p-4">
              <div className="flex items-start gap-3">
                <ProjectIconBadge
                  project={{ id: "review", key: normalizedKey || "PRJ", category }}
                  iconKey={iconKey}
                  size="lg"
                />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-primary/10 px-2 py-0.5 font-mono text-xs font-semibold text-primary">
                      {normalizedKey}
                    </span>
                    <h3 className="text-base font-semibold text-foreground">{name.trim()}</h3>
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {description.trim() || "No description provided."}
                  </p>
                </div>
              </div>

              <div className="mt-4 grid gap-3 border-t border-border pt-3 text-xs sm:grid-cols-2">
                <div>
                  <span className="text-muted-foreground">Methodology:</span>{" "}
                  <strong className="text-foreground">{methodology}</strong>
                </div>
                <div>
                  <span className="text-muted-foreground">Category:</span>{" "}
                  <strong className="text-foreground">{category}</strong>
                </div>
                <div>
                  <span className="text-muted-foreground">Visibility:</span>{" "}
                  <strong className="text-foreground">{visibility}</strong>
                </div>
                <div>
                  <span className="text-muted-foreground">Project Lead:</span>{" "}
                  <strong className="text-foreground">
                    {selectedLead ? selectedLead.full_name : "Creator (Default)"}
                  </strong>
                </div>
                {(startDate || targetDate) && (
                  <div className="sm:col-span-2">
                    <span className="text-muted-foreground">Schedule:</span>{" "}
                    <strong className="text-foreground">
                      {startDate || "TBD"} → {targetDate || "TBD"}
                    </strong>
                  </div>
                )}
              </div>
            </div>

            <div className="flex items-center justify-between rounded-lg border border-border bg-card px-3.5 py-2.5 text-xs">
              <span className="flex items-center gap-2 text-muted-foreground">
                <Users className="h-4 w-4 text-primary" />
                Initial assigned members
              </span>
              <span className="font-semibold text-foreground">
                Creator (Project Admin)
                {selectedLead ? ` + ${selectedLead.full_name} (Lead)` : ""}
                {initialMembers.length > 0 ? ` + ${initialMembers.length} member(s)` : ""}
              </span>
            </div>

            <div className="flex items-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50/60 px-3 py-2 text-xs text-indigo-900 dark:border-indigo-800/60 dark:bg-indigo-950/30 dark:text-indigo-200">
              <ShieldCheck className="h-4 w-4 shrink-0" />
              Project creation is validated and enforced by backend RBAC (`org:create_project`) and tenant RLS.
            </div>
          </div>
        )}

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-4">
          <div className="flex items-center gap-2">
            {step > 1 ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setErrorMsg(null);
                  setStep((s) => (s > 1 ? ((s - 1) as 1 | 2 | 3 | 4) : s));
                }}
              >
                <ChevronLeft className="h-4 w-4" />
                Back
              </Button>
            ) : (
              <Button type="button" variant="outline" onClick={onClose}>
                Cancel
              </Button>
            )}
          </div>

          <div className="flex items-center gap-2">
            {step < 4 && (
              <Button
                type="submit"
                variant="outline"
                loading={createMutation.isPending}
                disabled={name.trim().length < 2 || !keyValidFormat || keyDuplicate}
              >
                Quick Create Project
              </Button>
            )}
            {step < 4 ? (
              <Button type="button" onClick={handleNext}>
                Next: {STEPS.find((s) => s.id === step + 1)?.label ?? "Continue"}
                <ChevronRight className="h-4 w-4" />
              </Button>
            ) : (
              <Button type="submit" loading={createMutation.isPending}>
                {createMutation.isPending ? "Creating..." : "Create Project"}
              </Button>
            )}
          </div>
        </div>
      </form>
    </Dialog>
  );
}
