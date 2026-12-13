import { FormEvent, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MailPlus, Shield, Trash2, UserPlus, Users } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState, ErrorState, FilterBar, PageHeader } from "@/components/ui/feedback";
import { Input, SearchInput } from "@/components/ui/input";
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
import type { ProjectMemberRead } from "@/types/stage2";
import { formatProjectRoleLabel } from "@/utils/projectMeta";

export function ProjectPeoplePage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId, hasOrgPermission } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [inviteModalOpen, setInviteModalOpen] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<ProjectMemberRead | null>(null);
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const [addUserId, setAddUserId] = useState("");
  const [addRole, setAddRole] = useState("DEVELOPER");
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("GUEST");
  const [issuedToken, setIssuedToken] = useState<string | null>(null);

  const { data: project, isLoading: projLoading } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const perms = new Set(project?.my_permissions ?? []);
  const canViewMembers =
    perms.has("project:view_internal_comments") || perms.has("project:manage_members");
  const canManageMembers = perms.has("project:manage_members") && !project?.is_archived;
  const canAdminProject = perms.has("project:administer");
  const canInviteGuests = perms.has("project:invite_guests") && !project?.is_archived;
  const canViewOrgDir = hasOrgPermission("org:view_directory");

  const {
    data: members = [],
    isLoading: memLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId!, projectId),
    enabled: Boolean(orgId && projectId && canViewMembers),
  });

  const { data: orgMembersPage } = useQuery({
    queryKey: ["org-members-project-people", orgId],
    queryFn: () => taskflowApi.listOrgMembers(orgId!, { page: 1 }),
    enabled: Boolean(orgId && canManageMembers && canViewOrgDir),
  });

  const { data: invitations = [] } = useQuery({
    queryKey: ["project-invitations", orgId, projectId],
    queryFn: () => taskflowApi.listProjectInvitations(orgId!, projectId),
    enabled: Boolean(orgId && projectId && canInviteGuests),
    retry: false,
  });

  const addMemberMut = useMutation({
    mutationFn: () =>
      taskflowApi.addProjectMember(orgId!, projectId, { user_id: addUserId, role: addRole }),
    onSuccess: () => {
      setAddUserId("");
      setAddModalOpen(false);
      setBanner({ kind: "ok", text: "Member added to project." });
      queryClient.invalidateQueries({ queryKey: ["project-members", orgId, projectId] });
      queryClient.invalidateQueries({ queryKey: ["project-statistics", orgId, projectId] });
    },
    onError: (err) => {
      setBanner({
        kind: "err",
        text: err instanceof ApiRequestError ? err.message : "Failed to add project member.",
      });
    },
  });

  const updateMemberMut = useMutation({
    mutationFn: ({ id, role }: { id: string; role: string }) =>
      stage3Api.updateProjectMember(orgId!, projectId, id, role),
    onSuccess: () => {
      setBanner({ kind: "ok", text: "Project role updated." });
      queryClient.invalidateQueries({ queryKey: ["project-members", orgId, projectId] });
    },
    onError: (err) => {
      setBanner({
        kind: "err",
        text: err instanceof ApiRequestError ? err.message : "Failed to update member role.",
      });
    },
  });

  const removeMemberMut = useMutation({
    mutationFn: (id: string) => stage3Api.removeProjectMember(orgId!, projectId, id),
    onSuccess: () => {
      setRemoveTarget(null);
      setBanner({ kind: "ok", text: "Member removed from project." });
      queryClient.invalidateQueries({ queryKey: ["project-members", orgId, projectId] });
      queryClient.invalidateQueries({ queryKey: ["project-statistics", orgId, projectId] });
    },
    onError: (err) => {
      setRemoveTarget(null);
      setBanner({
        kind: "err",
        text: err instanceof ApiRequestError ? err.message : "Failed to remove member.",
      });
    },
  });

  const inviteMut = useMutation({
    mutationFn: () =>
      taskflowApi.createProjectInvitation(orgId!, projectId, {
        email: inviteEmail.trim(),
        role: inviteRole,
      }),
    onSuccess: (res) => {
      setInviteEmail("");
      setIssuedToken(res.invitation_token ?? null);
      setBanner({ kind: "ok", text: "Project invitation issued." });
      queryClient.invalidateQueries({ queryKey: ["project-invitations", orgId, projectId] });
    },
    onError: (err) => {
      setBanner({
        kind: "err",
        text: err instanceof ApiRequestError ? err.message : "Invitation failed.",
      });
    },
  });

  const filteredMembers = useMemo(() => {
    const q = search.trim().toLowerCase();
    return members.filter((m) => {
      if (roleFilter && m.role !== roleFilter) return false;
      if (q) {
        const hay = `${m.full_name} ${m.email} ${m.role}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [members, search, roleFilter]);

  const activeOrgUsersToAdd = useMemo(() => {
    const existingIds = new Set(members.map((m) => m.user_id));
    return (orgMembersPage?.items ?? []).filter(
      (m) => m.status === "ACTIVE" && !existingIds.has(m.user_id),
    );
  }, [orgMembersPage?.items, members]);

  if (!orgId) return <EmptyState title="Select an organization first" />;
  if (projLoading || memLoading) return <CardSkeleton count={2} />;
  if (!project) return <ErrorState message="Project not found." />;

  if (!canViewMembers) {
    return (
      <EmptyState
        title="Directory Restricted"
        description="External guests cannot browse internal project membership directories."
      />
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="People & Project Access"
        description="Manage project team roles and authorized external collaborator invitations."
        actions={
          <div className="flex flex-wrap gap-2">
            {canInviteGuests && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setIssuedToken(null);
                  setInviteModalOpen(true);
                }}
              >
                <MailPlus className="h-4 w-4" />
                Invite Collaborator
              </Button>
            )}
            {canManageMembers && (
              <Button type="button" size="sm" onClick={() => setAddModalOpen(true)}>
                <UserPlus className="h-4 w-4" />
                Add People
              </Button>
            )}
          </div>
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

      {/* Security Separation Note */}
      <Card className="border-indigo-200/80 bg-indigo-50/40 dark:border-indigo-900/60 dark:bg-indigo-950/20">
        <CardContent className="flex items-start gap-3 py-3.5 text-xs text-muted-foreground">
          <Shield className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
          <p>
            <strong className="text-foreground">Project-Scoped RBAC Boundary:</strong> Project roles (
            <span className="font-mono">PROJECT_ADMIN</span>,{" "}
            <span className="font-mono">PROJECT_LEAD</span>,{" "}
            <span className="font-mono">DEVELOPER</span>, <span className="font-mono">VIEWER</span>,{" "}
            <span className="font-mono">GUEST</span>) remain isolated from Organization roles (
            <span className="font-mono">ORG_OWNER</span>, <span className="font-mono">ORG_ADMIN</span>,{" "}
            <span className="font-mono">MEMBER</span>, <span className="font-mono">GUEST</span>). A
            Project Admin does not gain organization administration, and Guests only access
            explicitly shared projects.
          </p>
        </CardContent>
      </Card>

      <FilterBar>
        <SearchInput
          value={search}
          onValueChange={setSearch}
          placeholder="Search people by name or email..."
          containerClassName="min-w-[220px] flex-1 max-w-sm"
        />
        <Select
          aria-label="Filter by project role"
          value={roleFilter}
          onChange={(e) => setRoleFilter(e.target.value)}
          className="w-48"
        >
          <option value="">All Project Roles</option>
          <option value="PROJECT_ADMIN">Project Admin</option>
          <option value="PROJECT_LEAD">Project Lead</option>
          <option value="DEVELOPER">Developer</option>
          <option value="VIEWER">Viewer</option>
          <option value="GUEST">External Guest</option>
        </Select>
      </FilterBar>

      {isError ? (
        <ErrorState
          message={error instanceof Error ? error.message : "Failed to load project members."}
          onRetry={() => void refetch()}
        />
      ) : filteredMembers.length === 0 ? (
        <EmptyState
          icon={<Users className="h-5 w-5 text-primary" />}
          title="No matching project members"
          description="Try adjusting your search or add organization members to this project."
        />
      ) : (
        <DataTableContainer>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Project Role</TableHead>
                <TableHead>Membership Scope</TableHead>
                <TableHead>Joined</TableHead>
                {canManageMembers && <TableHead className="text-right">Action</TableHead>}
              </TableRow>
            </TableHeader>
            <tbody>
              {filteredMembers.map((m) => {
                const isLead = m.user_id === project.lead_id;
                const lockedAdminRow = m.role === "PROJECT_ADMIN" && !canAdminProject;
                return (
                  <TableRow key={m.id}>
                    <TableCell>
                      <div className="flex items-center gap-2.5">
                        <Avatar name={m.full_name} size="sm" />
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-medium text-foreground">{m.full_name}</span>
                            {isLead && (
                              <Badge variant="outline" className="text-[10px]">
                                Project Lead
                              </Badge>
                            )}
                          </div>
                        </div>
                      </div>
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">{m.email}</TableCell>
                    <TableCell>
                      {canManageMembers && !lockedAdminRow && m.role !== "GUEST" ? (
                        <Select
                          aria-label={`Project role for ${m.full_name}`}
                          value={m.role}
                          onChange={(e) =>
                            updateMemberMut.mutate({ id: m.id, role: e.target.value })
                          }
                          className="h-8 w-44 text-xs"
                        >
                          <option value="DEVELOPER">Developer</option>
                          <option value="VIEWER">Viewer</option>
                          <option value="PROJECT_LEAD">Project Lead</option>
                          {canAdminProject && <option value="PROJECT_ADMIN">Project Admin</option>}
                        </Select>
                      ) : (
                        <Badge variant={m.role === "GUEST" ? "secondary" : "default"}>
                          {formatProjectRoleLabel(m.role)}
                        </Badge>
                      )}
                    </TableCell>
                    <TableCell>
                      <Badge variant={m.role === "GUEST" ? "warning" : "success"}>
                        {m.role === "GUEST" ? "External Guest" : "Active Member"}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">
                      {new Date(m.joined_at).toLocaleDateString()}
                    </TableCell>
                    {canManageMembers && (
                      <TableCell className="text-right">
                        {!lockedAdminRow && (
                          <Button
                            type="button"
                            size="xs"
                            variant="ghost"
                            aria-label={`Remove ${m.full_name}`}
                            onClick={() => setRemoveTarget(m)}
                            className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            Remove
                          </Button>
                        )}
                      </TableCell>
                    )}
                  </TableRow>
                );
              })}
            </tbody>
          </Table>
        </DataTableContainer>
      )}

      {canInviteGuests && invitations.length > 0 && (
        <Card>
          <CardHeader className="border-b border-border pb-3">
            <CardTitle className="text-base">Pending &amp; Recent Project Invitations</CardTitle>
          </CardHeader>
          <CardContent className="divide-y divide-border pt-2 text-xs">
            {invitations.slice(0, 6).map((inv) => {
              const st = inv.accepted_at
                ? "ACCEPTED"
                : inv.revoked_at
                  ? "REVOKED"
                  : new Date(inv.expires_at) <= new Date()
                    ? "EXPIRED"
                    : "PENDING";
              return (
                <div key={inv.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <div>
                    <p className="font-medium text-foreground">{inv.email}</p>
                    <p className="text-muted-foreground">
                      Role: {formatProjectRoleLabel(inv.role)} · Expires{" "}
                      {new Date(inv.expires_at).toLocaleDateString()}
                    </p>
                  </div>
                  <Badge variant={st === "PENDING" ? "default" : "secondary"}>{st}</Badge>
                </div>
              );
            })}
          </CardContent>
        </Card>
      )}

      {/* Add People Modal */}
      <Dialog
        open={addModalOpen}
        onClose={() => setAddModalOpen(false)}
        title="Add People to Project"
        description="Grant an existing organization member access to this project."
      >
        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            if (addUserId) addMemberMut.mutate();
          }}
          className="space-y-4"
        >
          <div>
            <label className="mb-1 block text-xs font-medium text-foreground">
              Organization Member
            </label>
            <Select required value={addUserId} onChange={(e) => setAddUserId(e.target.value)}>
              <option value="">Select organization member...</option>
              {activeOrgUsersToAdd.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.full_name} ({m.email}) — {m.role}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-foreground">Project Role</label>
            <Select value={addRole} onChange={(e) => setAddRole(e.target.value)}>
              <option value="DEVELOPER">Developer</option>
              <option value="VIEWER">Viewer</option>
              <option value="PROJECT_LEAD">Project Lead</option>
              {canAdminProject && <option value="PROJECT_ADMIN">Project Admin</option>}
              <option value="GUEST">External Guest</option>
            </Select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setAddModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={addMemberMut.isPending} disabled={!addUserId}>
              Add to Project
            </Button>
          </div>
        </form>
      </Dialog>

      {/* Invite Collaborator Modal */}
      <Dialog
        open={inviteModalOpen}
        onClose={() => setInviteModalOpen(false)}
        title="Invite Project Collaborator"
        description="Send a single-use project invitation email to an external guest or collaborator."
      >
        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            inviteMut.mutate();
          }}
          className="space-y-4"
        >
          {issuedToken && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2.5 text-xs text-emerald-900 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200">
              Invitation issued! Acceptance link:{" "}
              <Link
                to={`/invitations/accept?type=project&token=${encodeURIComponent(issuedToken)}`}
                className="font-mono font-semibold underline"
              >
                /invitations/accept?type=project&amp;token={issuedToken}
              </Link>
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs font-medium text-foreground">Email Address</label>
            <Input
              type="email"
              required
              placeholder="client@partner.com"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-foreground">Assigned Role</label>
            <Select value={inviteRole} onChange={(e) => setInviteRole(e.target.value)}>
              <option value="GUEST">External Guest (Strictly project-scoped)</option>
              <option value="VIEWER">Viewer</option>
              <option value="DEVELOPER">Developer</option>
              <option value="PROJECT_LEAD">Project Lead</option>
            </Select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setInviteModalOpen(false)}>
              Close
            </Button>
            <Button type="submit" loading={inviteMut.isPending}>
              Send Invitation
            </Button>
          </div>
        </form>
      </Dialog>

      <ConfirmDialog
        open={Boolean(removeTarget)}
        title="Remove Project Member"
        description={`Remove ${removeTarget?.full_name} from ${project.name}? They will immediately lose project access.`}
        confirmLabel="Remove Member"
        destructive
        loading={removeMemberMut.isPending}
        onCancel={() => setRemoveTarget(null)}
        onConfirm={() => {
          if (removeTarget) removeMemberMut.mutate(removeTarget.id);
        }}
      />
    </div>
  );
}
