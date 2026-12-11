import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderKanban, MailPlus } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function ProjectsPage() {
  const { activeOrgId, hasOrgPermission } = useAuth();
  const queryClient = useQueryClient();

  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("GUEST");
  const [issuedToken, setIssuedToken] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data: projects = [], isLoading } = useQuery({
    queryKey: ["org-projects", activeOrgId],
    queryFn: () => taskflowApi.listOrgProjects(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  const activeProject = projects.find((p) => p.id === selectedProjectId) ?? projects[0] ?? null;

  const { data: projectMembers = [] } = useQuery({
    queryKey: ["project-members", activeOrgId, activeProject?.id],
    queryFn: () => taskflowApi.listProjectMembers(activeOrgId!, activeProject!.id),
    enabled: Boolean(
      activeOrgId &&
        activeProject &&
        activeProject.my_permissions.includes("project:view_internal_comments"),
    ),
  });

  const inviteMutation = useMutation({
    mutationFn: () =>
      taskflowApi.createProjectInvitation(activeOrgId!, activeProject!.id, {
        email: inviteEmail.trim(),
        role: inviteRole,
      }),
    onSuccess: (res) => {
      setInviteEmail("");
      setError(null);
      setIssuedToken(res.invitation_token ?? null);
      queryClient.invalidateQueries({ queryKey: ["project-members", activeOrgId, activeProject?.id] });
    },
    onError: (err) => {
      setError(err instanceof ApiRequestError ? err.message : "Invitation failed.");
    },
  });

  if (!activeOrgId) {
    return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  }

  function handleInvite(e: FormEvent) {
    e.preventDefault();
    if (!activeProject) return;
    inviteMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Projects & External Guest Access</h1>
        <p className="text-sm text-muted-foreground">
          Stage 2 Project RBAC foundation (`PROJECT_ADMIN`, `PROJECT_LEAD`, `DEVELOPER`, `VIEWER`, `GUEST`).
        </p>
      </div>

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading projects...</p>
      ) : projects.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            {hasOrgPermission("org:create_project")
              ? "No projects yet. Create a project from Organization Overview."
              : "No projects have been assigned to your account yet."}
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-6 md:grid-cols-3">
          <div className="space-y-2">
            {projects.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => setSelectedProjectId(p.id)}
                className={`w-full rounded-lg border p-3 text-left transition-colors ${
                  activeProject?.id === p.id
                    ? "border-primary bg-primary/5"
                    : "border-border bg-white hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-semibold text-primary">{p.key}</span>
                  <Badge variant="outline">{p.my_project_role}</Badge>
                </div>
                <p className="mt-1 font-medium text-slate-900">{p.name}</p>
              </button>
            ))}
          </div>

          {activeProject && (
            <div className="space-y-6 md:col-span-2">
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <FolderKanban className="h-4 w-4 text-primary" />
                    {activeProject.key} — {activeProject.name}
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  <div>
                    <p className="mb-1.5 text-xs font-semibold uppercase text-muted-foreground">
                      Effective Project Permissions
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {activeProject.my_permissions.map((perm) => (
                        <Badge key={perm} variant="secondary">
                          {perm}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  <div className="border-t pt-3">
                    <p className="mb-2 text-xs font-semibold uppercase text-muted-foreground">
                      Project Members ({projectMembers.length})
                    </p>
                    <div className="space-y-1.5">
                      {projectMembers.map((pm) => (
                        <div
                          key={pm.id}
                          className="flex items-center justify-between rounded border px-3 py-1.5 text-xs"
                        >
                          <span>
                            {pm.full_name} ({pm.email})
                          </span>
                          <Badge variant={pm.role === "GUEST" ? "secondary" : "default"}>
                            {pm.role}
                          </Badge>
                        </div>
                      ))}
                    </div>
                  </div>
                </CardContent>
              </Card>

              {activeProject.my_permissions.includes("project:invite_guests") && (
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <MailPlus className="h-4 w-4 text-primary" />
                      Invite Collaborator / External Guest
                    </CardTitle>
                  </CardHeader>
                  <CardContent>
                    <form onSubmit={handleInvite} className="grid gap-3 sm:grid-cols-3">
                      {error && <p className="sm:col-span-3 text-sm text-destructive">{error}</p>}
                      {issuedToken && (
                        <div className="sm:col-span-3 rounded border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-900">
                          Guest invitation link:{" "}
                          <Link
                            to={`/invitations/accept?type=project&token=${encodeURIComponent(issuedToken)}`}
                            className="font-mono font-semibold underline"
                          >
                            /invitations/accept?type=project&token={issuedToken}
                          </Link>
                        </div>
                      )}
                      <Input
                        type="email"
                        required
                        placeholder="client@partner.com"
                        className="sm:col-span-2"
                        value={inviteEmail}
                        onChange={(e) => setInviteEmail(e.target.value)}
                      />
                      <select
                        value={inviteRole}
                        onChange={(e) => setInviteRole(e.target.value)}
                        className="h-9 rounded-md border border-input bg-background px-2.5 text-sm"
                      >
                        <option value="GUEST">GUEST (External)</option>
                        <option value="VIEWER">VIEWER</option>
                        <option value="DEVELOPER">DEVELOPER</option>
                        <option value="PROJECT_LEAD">PROJECT_LEAD</option>
                      </select>
                      <div className="sm:col-span-3">
                        <Button type="submit" disabled={inviteMutation.isPending}>
                          {inviteMutation.isPending ? "Sending..." : "Send Project Invitation"}
                        </Button>
                      </div>
                    </form>
                  </CardContent>
                </Card>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
