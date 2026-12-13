import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MailPlus } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function InvitationsPage() {
  const { activeOrgId } = useAuth();
  const queryClient = useQueryClient();

  const [email, setEmail] = useState("");
  const [role, setRole] = useState("MEMBER");
  const [teamId, setTeamId] = useState("");
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data: invitations = [], isLoading } = useQuery({
    queryKey: ["org-invitations", activeOrgId],
    queryFn: () => taskflowApi.listOrgInvitations(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  const { data: teams = [] } = useQuery({
    queryKey: ["org-teams", activeOrgId],
    queryFn: () => taskflowApi.listTeams(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      taskflowApi.createOrgInvitation(activeOrgId!, {
        email: email.trim(),
        role,
        team_id: teamId || null,
      }),
    onSuccess: (res) => {
      setEmail("");
      setError(null);
      setCreatedToken(res.invitation_token ?? null);
      queryClient.invalidateQueries({ queryKey: ["org-invitations", activeOrgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiRequestError ? err.message : "Failed to issue invitation.");
    },
  });

  const revokeMutation = useMutation({
    mutationFn: (invId: string) => taskflowApi.revokeOrgInvitation(activeOrgId!, invId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["org-invitations", activeOrgId] });
    },
  });

  if (!activeOrgId) {
    return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    createMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Organization Invitations</h1>
        <p className="text-sm text-muted-foreground">
          Issue expiring, single-use tokens to invite employees or external collaborators.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <MailPlus className="h-4 w-4 text-primary" />
            Invite Member to Organization
          </CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="grid gap-3 md:grid-cols-4">
            {error && <p className="md:col-span-4 text-sm text-destructive">{error}</p>}
            {createdToken && (
              <div className="md:col-span-4 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200">
                Invitation issued! Test acceptance URL:{" "}
                <Link
                  to={`/invitations/accept?type=org&token=${encodeURIComponent(createdToken)}`}
                  className="font-mono font-semibold underline"
                >
                  /invitations/accept?type=org&token={createdToken}
                </Link>
              </div>
            )}
            <Input
              type="email"
              required
              placeholder="colleague@company.com"
              className="md:col-span-2"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <select
              value={role}
              onChange={(e) => setRole(e.target.value)}
              className="h-9 rounded-md border border-input bg-card px-2.5 text-sm text-foreground"
            >
              <option value="MEMBER">MEMBER</option>
              <option value="ORG_ADMIN">ORG_ADMIN</option>
              <option value="GUEST">GUEST</option>
            </select>
            <select
              value={teamId}
              onChange={(e) => setTeamId(e.target.value)}
              disabled={role === "GUEST"}
              className="h-9 rounded-md border border-input bg-card px-2.5 text-sm text-foreground disabled:opacity-50"
            >
              <option value="">Optional team...</option>
              {teams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
            <div className="md:col-span-4">
              <Button type="submit" disabled={createMutation.isPending}>
                {createMutation.isPending ? "Sending..." : "Send Invitation"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Issued Invitations</CardTitle>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <p className="text-sm text-muted-foreground">Loading invitations...</p>
          ) : invitations.length === 0 ? (
            <p className="text-sm text-muted-foreground">No organization invitations yet.</p>
          ) : (
            <div className="space-y-2">
              {invitations.map((inv) => {
                const statusLabel = inv.accepted_at
                  ? "ACCEPTED"
                  : inv.revoked_at
                    ? "REVOKED"
                    : new Date(inv.expires_at) <= new Date()
                      ? "EXPIRED"
                      : "PENDING";
                return (
                  <div
                    key={inv.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2 text-sm"
                  >
                    <div>
                      <p className="font-medium">{inv.email}</p>
                      <p className="text-xs text-muted-foreground">
                        Role: {inv.role} • Expires {new Date(inv.expires_at).toLocaleString()}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge variant={statusLabel === "PENDING" ? "default" : "secondary"}>
                        {statusLabel}
                      </Badge>
                      {statusLabel === "PENDING" && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => revokeMutation.mutate(inv.id)}
                        >
                          Revoke
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
