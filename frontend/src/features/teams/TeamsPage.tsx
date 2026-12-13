import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, UsersRound } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function TeamsPage() {
  const { activeOrgId, hasOrgPermission } = useAuth();
  const queryClient = useQueryClient();
  const canManage = hasOrgPermission("org:manage_teams");

  const [name, setName] = useState("");
  const [department, setDepartment] = useState("");
  const [description, setDescription] = useState("");
  const [leadId, setLeadId] = useState("");
  const [error, setError] = useState<string | null>(null);

  const { data: teams = [], isLoading } = useQuery({
    queryKey: ["org-teams", activeOrgId],
    queryFn: () => taskflowApi.listTeams(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  const { data: membersData } = useQuery({
    queryKey: ["org-members-for-teams", activeOrgId],
    queryFn: () => taskflowApi.listOrgMembers(activeOrgId!, { page: 1 }),
    enabled: Boolean(activeOrgId && canManage),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      taskflowApi.createTeam(activeOrgId!, {
        name: name.trim(),
        department: department.trim() || undefined,
        description: description.trim() || undefined,
        lead_id: leadId || null,
      }),
    onSuccess: () => {
      setName("");
      setDepartment("");
      setDescription("");
      setLeadId("");
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["org-teams", activeOrgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiRequestError ? err.message : "Failed to create team.");
    },
  });

  if (!activeOrgId) {
    return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  }

  function handleCreate(e: FormEvent) {
    e.preventDefault();
    setError(null);
    createMutation.mutate();
  }

  const eligibleMembers = membersData?.items.filter((m) => m.role !== "GUEST" && m.status === "ACTIVE") ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Teams & Departments</h1>
        <p className="text-sm text-muted-foreground">
          Organize internal engineering and product groups within your organization.
        </p>
      </div>

      {canManage && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Plus className="h-4 w-4 text-primary" />
              Create Team
            </CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreate} className="grid gap-3 md:grid-cols-2">
              {error && <p className="md:col-span-2 text-sm text-destructive">{error}</p>}
              <Input
                required
                placeholder="Team Name (e.g. Core Platform)"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <Input
                placeholder="Department (e.g. Engineering)"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
              />
              <Input
                placeholder="Description"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
              <select
                value={leadId}
                onChange={(e) => setLeadId(e.target.value)}
                className="h-9 rounded-md border border-input bg-card px-2.5 text-sm text-foreground"
              >
                <option value="">Assign Team Lead (optional)</option>
                {eligibleMembers.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.full_name} ({m.email})
                  </option>
                ))}
              </select>
              <div className="md:col-span-2">
                <Button type="submit" disabled={createMutation.isPending}>
                  {createMutation.isPending ? "Creating..." : "Create Team"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading teams...</p>
      ) : teams.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            No teams created yet.
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {teams.map((t) => (
            <Link key={t.id} to={`/teams/${t.id}`}>
              <Card className="h-full transition-shadow hover:shadow-md">
                <CardHeader className="pb-2">
                  <div className="flex items-start justify-between gap-2">
                    <CardTitle className="flex items-center gap-2 text-base">
                      <UsersRound className="h-4 w-4 text-primary" />
                      {t.name}
                    </CardTitle>
                    {t.department && <Badge variant="secondary">{t.department}</Badge>}
                  </div>
                </CardHeader>
                <CardContent className="space-y-2 text-sm text-muted-foreground">
                  <p className="line-clamp-2">{t.description || "No description provided."}</p>
                  <p className="text-xs font-medium text-foreground">{t.member_count} members</p>
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
