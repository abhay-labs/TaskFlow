import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Component, Edit3, ExternalLink, Plus, RotateCcw, Trash2 } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState, ErrorState, FilterBar, PageHeader } from "@/components/ui/feedback";
import { Input, SearchInput, Textarea } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { CardSkeleton } from "@/components/ui/skeleton";
import {
  DataTableContainer,
  Table,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { ComponentRead } from "@/types/stage3";

export function ProjectComponentsPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [search, setSearch] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ComponentRead | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ComponentRead | null>(null);
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [leadId, setLeadId] = useState("");

  const { data: project } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const canManage =
    Boolean(project?.my_permissions.includes("project:manage_components")) &&
    !project?.is_archived;
  const canViewMembers = Boolean(
    project?.my_permissions.includes("project:view_internal_comments"),
  );

  const {
    data: components = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["project-components", orgId, projectId, showArchived],
    queryFn: () => stage3Api.listComponents(orgId!, projectId, showArchived),
    enabled: Boolean(orgId && projectId),
  });

  const { data: members = [] } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId!, projectId),
    enabled: Boolean(orgId && projectId && canViewMembers),
  });

  const saveMut = useMutation({
    mutationFn: () => {
      if (editing) {
        return stage3Api.updateComponent(orgId!, projectId, editing.id, {
          name: name.trim(),
          description: description.trim() || null,
          lead_id: leadId || null,
        });
      }
      return stage3Api.createComponent(orgId!, projectId, {
        name: name.trim(),
        description: description.trim() || undefined,
        lead_id: leadId || null,
      });
    },
    onSuccess: () => {
      setModalOpen(false);
      setEditing(null);
      setBanner({
        kind: "ok",
        text: editing ? "Component updated." : "Component created.",
      });
      queryClient.invalidateQueries({ queryKey: ["project-components", orgId, projectId] });
    },
    onError: (err) => {
      setBanner({
        kind: "err",
        text: err instanceof ApiRequestError ? err.message : "Failed to save component.",
      });
    },
  });

  const toggleArchiveMut = useMutation({
    mutationFn: (comp: ComponentRead) =>
      stage3Api.updateComponent(orgId!, projectId, comp.id, { is_archived: !comp.is_archived }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["project-components", orgId, projectId] });
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => stage3Api.deleteComponent(orgId!, projectId, id),
    onSuccess: () => {
      setDeleteTarget(null);
      setBanner({ kind: "ok", text: "Component deleted." });
      queryClient.invalidateQueries({ queryKey: ["project-components", orgId, projectId] });
    },
    onError: (err) => {
      setDeleteTarget(null);
      setBanner({
        kind: "err",
        text: err instanceof ApiRequestError ? err.message : "Failed to delete component.",
      });
    },
  });

  function openCreate() {
    setEditing(null);
    setName("");
    setDescription("");
    setLeadId("");
    setModalOpen(true);
  }

  function openEdit(comp: ComponentRead) {
    setEditing(comp);
    setName(comp.name);
    setDescription(comp.description || "");
    setLeadId(comp.lead_id || "");
    setModalOpen(true);
  }

  if (!orgId) return <EmptyState title="Select an organization first" />;
  const orgQuery = `?org=${encodeURIComponent(orgId)}`;
  const filtered = components.filter((c) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return `${c.name} ${c.description ?? ""} ${c.lead_name ?? ""}`.toLowerCase().includes(q);
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Components"
        description="Organize subsystems, service areas, and ownership leads within this project."
        actions={
          canManage ? (
            <Button type="button" size="sm" onClick={openCreate}>
              <Plus className="h-4 w-4" />
              Create Component
            </Button>
          ) : undefined
        }
      />

      {banner && (
        <div
          className={`rounded-lg border px-3.5 py-2.5 text-sm ${
            banner.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200"
              : "border-destructive/30 bg-destructive/10 text-destructive"
          }`}
        >
          {banner.text}
        </div>
      )}

      <FilterBar>
        <SearchInput
          value={search}
          onValueChange={setSearch}
          placeholder="Filter components by name or lead..."
          containerClassName="min-w-[220px] flex-1 max-w-sm"
        />
        <label className="inline-flex items-center gap-2 text-xs text-muted-foreground">
          <input
            type="checkbox"
            checked={showArchived}
            onChange={(e) => setShowArchived(e.target.checked)}
            className="rounded border-input accent-primary"
          />
          Show archived components
        </label>
      </FilterBar>

      {isLoading ? (
        <CardSkeleton count={2} />
      ) : isError ? (
        <ErrorState
          message={error instanceof Error ? error.message : "Failed to load components."}
          onRetry={() => void refetch()}
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={<Component className="h-5 w-5 text-primary" />}
          title="No components found"
          description={
            canManage
              ? "Create components such as Auth, API Gateway, or Billing UI to group related issues."
              : "No project components have been configured yet."
          }
          action={
            canManage ? (
              <Button type="button" size="sm" onClick={openCreate}>
                <Plus className="h-4 w-4" />
                Create Component
              </Button>
            ) : undefined
          }
        />
      ) : (
        <DataTableContainer>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Component</TableHead>
                <TableHead>Description</TableHead>
                <TableHead>Component Lead</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="text-right">Issues &amp; Actions</TableHead>
              </TableRow>
            </TableHeader>
            <tbody>
              {filtered.map((comp) => (
                <TableRow key={comp.id}>
                  <TableCell className="font-semibold text-foreground">{comp.name}</TableCell>
                  <TableCell className="max-w-md text-xs text-muted-foreground">
                    {comp.description || "—"}
                  </TableCell>
                  <TableCell>
                    {comp.lead_name ? (
                      <div className="flex items-center gap-2 text-xs">
                        <Avatar name={comp.lead_name} size="xs" />
                        <span className="font-medium text-foreground">{comp.lead_name}</span>
                      </div>
                    ) : (
                      <span className="text-xs text-muted-foreground">Unassigned</span>
                    )}
                  </TableCell>
                  <TableCell>
                    <Badge variant={comp.is_archived ? "secondary" : "success"}>
                      {comp.is_archived ? "Archived" : "Active"}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-1.5">
                      <Link
                        to={`/projects/${projectId}/issues${orgQuery}&component_id=${encodeURIComponent(comp.id)}`}
                      >
                        <Button size="xs" variant="outline">
                          Issues
                          <ExternalLink className="h-3 w-3" />
                        </Button>
                      </Link>
                      {canManage && (
                        <>
                          <Button
                            size="xs"
                            variant="ghost"
                            aria-label={`Edit ${comp.name}`}
                            onClick={() => openEdit(comp)}
                          >
                            <Edit3 className="h-3.5 w-3.5" />
                          </Button>
                          <Button
                            size="xs"
                            variant="ghost"
                            aria-label={comp.is_archived ? `Restore ${comp.name}` : `Archive ${comp.name}`}
                            onClick={() => toggleArchiveMut.mutate(comp)}
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                          </Button>
                          <Button
                            size="xs"
                            variant="ghost"
                            aria-label={`Delete ${comp.name}`}
                            onClick={() => setDeleteTarget(comp)}
                            className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </tbody>
          </Table>
        </DataTableContainer>
      )}

      <Card className="border-dashed">
        <CardContent className="py-3 text-xs text-muted-foreground">
          <strong>Releases / Fix Versions:</strong> Release version tracking is not yet exposed in the backend API, so only backend-backed Components are displayed here.
        </CardContent>
      </Card>

      <Dialog
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? `Edit Component — ${editing.name}` : "Create Component"}
        description="Group issues by subsystem and assign a component owner."
      >
        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            saveMut.mutate();
          }}
          className="space-y-4"
        >
          <div>
            <label className="mb-1 block text-xs font-medium text-foreground">Component Name *</label>
            <Input
              required
              placeholder="Authentication & RBAC"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-foreground">Component Lead</label>
            <Select value={leadId} onChange={(e) => setLeadId(e.target.value)}>
              <option value="">Unassigned</option>
              {members
                .filter((m) => m.role !== "GUEST")
                .map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.full_name}
                  </option>
                ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-foreground">Description</label>
            <Textarea
              rows={3}
              placeholder="Services and boundaries owned by this component..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={saveMut.isPending}>
              {editing ? "Save Component" : "Create Component"}
            </Button>
          </div>
        </form>
      </Dialog>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete Component"
        description={`Delete "${deleteTarget?.name}"? Existing issues will remain intact with the component unlinked.`}
        confirmLabel="Delete Component"
        destructive
        loading={deleteMut.isPending}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) deleteMut.mutate(deleteTarget.id);
        }}
      />
    </div>
  );
}
