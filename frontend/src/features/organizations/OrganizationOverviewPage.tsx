import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, FolderPlus, Plus, Shield } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function OrganizationOverviewPage() {
  const {
    organizations,
    activeOrgId,
    activeRole,
    isSuperAdmin,
    hasOrgPermission,
    refreshSessionData,
  } = useAuth();
  const queryClient = useQueryClient();

  const activeOrg = organizations.find((o) => o.id === activeOrgId) ?? null;

  const [orgName, setOrgName] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [orgDesc, setOrgDesc] = useState("");
  const [orgErr, setOrgErr] = useState<string | null>(null);

  const [projKey, setProjKey] = useState("");
  const [projName, setProjName] = useState("");
  const [projErr, setProjErr] = useState<string | null>(null);

  const { data: projects = [], isLoading: projectsLoading } = useQuery({
    queryKey: ["org-projects", activeOrgId],
    queryFn: () => taskflowApi.listOrgProjects(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  const createOrgMutation = useMutation({
    mutationFn: () =>
      taskflowApi.createOrganization({
        name: orgName.trim(),
        slug: orgSlug.trim().toLowerCase(),
        description: orgDesc.trim() || undefined,
      }),
    onSuccess: async () => {
      setOrgName("");
      setOrgSlug("");
      setOrgDesc("");
      setOrgErr(null);
      await refreshSessionData();
    },
    onError: (err) => {
      setOrgErr(err instanceof ApiRequestError ? err.message : "Failed to create organization.");
    },
  });

  const createProjectMutation = useMutation({
    mutationFn: () =>
      taskflowApi.createProject(activeOrgId!, {
        key: projKey.trim().toUpperCase(),
        name: projName.trim(),
      }),
    onSuccess: () => {
      setProjKey("");
      setProjName("");
      setProjErr(null);
      queryClient.invalidateQueries({ queryKey: ["org-projects", activeOrgId] });
    },
    onError: (err) => {
      setProjErr(err instanceof ApiRequestError ? err.message : "Failed to create project.");
    },
  });

  function handleCreateOrg(e: FormEvent) {
    e.preventDefault();
    setOrgErr(null);
    createOrgMutation.mutate();
  }

  function handleCreateProject(e: FormEvent) {
    e.preventDefault();
    setProjErr(null);
    createProjectMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Organization Overview</h1>
          <p className="text-sm text-muted-foreground">
            Multi-tenant workspace isolated with PostgreSQL Row-Level Security and RBAC.
          </p>
        </div>
        {activeOrg && (
          <div className="flex items-center gap-2">
            <Badge variant={activeOrg.status === "ACTIVE" ? "success" : "destructive"}>
              {activeOrg.status}
            </Badge>
            <Badge variant="outline">{activeRole}</Badge>
          </div>
        )}
      </div>

      {activeOrg ? (
        <div className="grid gap-6 md:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Building2 className="h-4 w-4 text-primary" />
                {activeOrg.name}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Slug</span>
                <span className="font-mono">{activeOrg.slug}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Organization ID</span>
                <span className="font-mono text-xs">{activeOrg.id}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Description</span>
                <span>{activeOrg.description || "No description set"}</span>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Shield className="h-4 w-4 text-primary" />
                Projects ({projects.length})
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {projectsLoading ? (
                <p className="text-sm text-muted-foreground">Loading projects...</p>
              ) : projects.length === 0 ? (
                <p className="text-sm text-muted-foreground">No projects in this organization yet.</p>
              ) : (
                <ul className="space-y-2">
                  {projects.map((p) => (
                    <li
                      key={p.id}
                      className="flex items-center justify-between rounded-md border px-3 py-2 text-sm"
                    >
                      <div>
                        <span className="mr-2 font-mono text-xs font-semibold text-primary">
                          {p.key}
                        </span>
                        <span className="font-medium">{p.name}</span>
                      </div>
                      <Badge variant="secondary">{p.my_project_role ?? "MEMBER"}</Badge>
                    </li>
                  ))}
                </ul>
              )}

              {hasOrgPermission("org:create_project") && (
                <form onSubmit={handleCreateProject} className="space-y-3 border-t pt-3">
                  <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-600">
                    <FolderPlus className="h-3.5 w-3.5" />
                    Quick Create Project
                  </p>
                  {projErr && <p className="text-xs text-destructive">{projErr}</p>}
                  <div className="grid grid-cols-3 gap-2">
                    <Input
                      required
                      placeholder="KEY (e.g. CORE)"
                      value={projKey}
                      onChange={(e) => setProjKey(e.target.value.toUpperCase())}
                      maxLength={10}
                    />
                    <Input
                      required
                      placeholder="Project name"
                      className="col-span-2"
                      value={projName}
                      onChange={(e) => setProjName(e.target.value)}
                    />
                  </div>
                  <Button type="submit" size="sm" disabled={createProjectMutation.isPending}>
                    {createProjectMutation.isPending ? "Creating..." : "Create Project"}
                  </Button>
                </form>
              )}
            </CardContent>
          </Card>
        </div>
      ) : (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            You do not belong to an organization yet. Ask an administrator for an invitation.
          </CardContent>
        </Card>
      )}

      {isSuperAdmin && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Plus className="h-4 w-4 text-primary" />
              Create Organization (Super Admin Only)
            </CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreateOrg} className="grid gap-3 md:grid-cols-3">
              {orgErr && <p className="md:col-span-3 text-sm text-destructive">{orgErr}</p>}
              <Input
                required
                placeholder="Organization Name"
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
              />
              <Input
                required
                placeholder="slug (e.g. acme-eng)"
                value={orgSlug}
                onChange={(e) => setOrgSlug(e.target.value)}
              />
              <Input
                placeholder="Description (optional)"
                value={orgDesc}
                onChange={(e) => setOrgDesc(e.target.value)}
              />
              <div className="md:col-span-3">
                <Button type="submit" disabled={createOrgMutation.isPending}>
                  {createOrgMutation.isPending ? "Creating organization..." : "Create Organization"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
