import { FormEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Trash2, UserPlus } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function TeamDetailPage() {
  const { teamId } = useParams<{ teamId: string }>();
  const { activeOrgId, hasOrgPermission } = useAuth();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const canManage = hasOrgPermission("org:manage_teams");

  const [name, setName] = useState("");
  const [department, setDepartment] = useState("");
  const [addUserId, setAddUserId] = useState("");
  const [addRole, setAddRole] = useState("MEMBER");
  const [error, setError] = useState<string | null>(null);

  const { data: team, isLoading } = useQuery({
    queryKey: ["team-detail", activeOrgId, teamId],
    queryFn: () => taskflowApi.getTeam(activeOrgId!, teamId!),
    enabled: Boolean(activeOrgId && teamId),
  });

  const { data: orgMembers } = useQuery({
    queryKey: ["org-members-team-detail", activeOrgId],
    queryFn: () => taskflowApi.listOrgMembers(activeOrgId!, { page: 1 }),
    enabled: Boolean(activeOrgId && canManage),
  });

  useEffect(() => {
    if (team) {
      setName(team.name);
      setDepartment(team.department ?? "");
    }
  }, [team]);

  const updateMutation = useMutation({
    mutationFn: () =>
      taskflowApi.updateTeam(activeOrgId!, teamId!, {
        name: name.trim(),
        department: department.trim() || undefined,
      }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["team-detail", activeOrgId, teamId] });
    },
    onError: (err) => setError(err instanceof ApiRequestError ? err.message : "Update failed."),
  });

  const addMemberMutation = useMutation({
    mutationFn: () =>
      taskflowApi.addTeamMember(activeOrgId!, teamId!, { user_id: addUserId, role: addRole }),
    onSuccess: () => {
      setAddUserId("");
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["team-detail", activeOrgId, teamId] });
    },
    onError: (err) => setError(err instanceof ApiRequestError ? err.message : "Failed to add member."),
  });

  const removeMemberMutation = useMutation({
    mutationFn: (userId: string) => taskflowApi.removeTeamMember(activeOrgId!, teamId!, userId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["team-detail", activeOrgId, teamId] });
    },
  });

  const deleteTeamMutation = useMutation({
    mutationFn: () => taskflowApi.deleteTeam(activeOrgId!, teamId!),
    onSuccess: () => navigate("/teams"),
  });

  if (isLoading || !team) {
    return <p className="text-sm text-muted-foreground">Loading team details...</p>;
  }

  const availableMembers =
    orgMembers?.items.filter(
      (m) =>
        m.role !== "GUEST" &&
        m.status === "ACTIVE" &&
        !team.members.some((tm) => tm.user_id === m.user_id),
    ) ?? [];

  function handleUpdate(e: FormEvent) {
    e.preventDefault();
    updateMutation.mutate();
  }

  function handleAddMember(e: FormEvent) {
    e.preventDefault();
    if (addUserId) addMemberMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <div className="space-y-1">
          <Link to="/teams" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Teams
          </Link>
          <h1 className="text-2xl font-semibold tracking-tight">{team.name}</h1>
        </div>
        {canManage && (
          <Button variant="outline" size="sm" onClick={() => deleteTeamMutation.mutate()}>
            Archive Team
          </Button>
        )}
      </div>

      {error && (
        <div className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </div>
      )}

      {canManage && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Edit Team Details</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleUpdate} className="grid gap-3 md:grid-cols-3">
              <Input required value={name} onChange={(e) => setName(e.target.value)} />
              <Input
                placeholder="Department"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
              />
              <Button type="submit" disabled={updateMutation.isPending}>
                Save Changes
              </Button>
            </form>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Team Members ({team.members.length})</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {canManage && (
            <form onSubmit={handleAddMember} className="flex flex-wrap gap-2 border-b pb-4">
              <select
                value={addUserId}
                onChange={(e) => setAddUserId(e.target.value)}
                className="min-w-[220px] rounded-md border border-input bg-background px-2.5 py-1.5 text-sm"
              >
                <option value="">Select organization member...</option>
                {availableMembers.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.full_name} ({m.email})
                  </option>
                ))}
              </select>
              <select
                value={addRole}
                onChange={(e) => setAddRole(e.target.value)}
                className="rounded-md border border-input bg-background px-2.5 py-1.5 text-sm"
              >
                <option value="MEMBER">MEMBER</option>
                <option value="LEAD">LEAD</option>
              </select>
              <Button type="submit" size="sm" disabled={!addUserId || addMemberMutation.isPending}>
                <UserPlus className="h-4 w-4" />
                Add Member
              </Button>
            </form>
          )}

          {team.members.length === 0 ? (
            <p className="text-sm text-muted-foreground">No members assigned to this team yet.</p>
          ) : (
            <div className="space-y-2">
              {team.members.map((m) => (
                <div
                  key={m.id}
                  className="flex items-center justify-between rounded-md border px-3 py-2 text-sm"
                >
                  <div>
                    <p className="font-medium">{m.full_name}</p>
                    <p className="text-xs text-muted-foreground">{m.email}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={m.role === "LEAD" ? "default" : "secondary"}>{m.role}</Badge>
                    {canManage && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => removeMemberMutation.mutate(m.user_id)}
                      >
                        <Trash2 className="h-3.5 w-3.5 text-destructive" />
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
