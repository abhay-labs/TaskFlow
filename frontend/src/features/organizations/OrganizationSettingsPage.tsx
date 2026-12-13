import { FormEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function OrganizationSettingsPage() {
  const { activeOrgId, organizations, activeRole, isSuperAdmin, refreshSessionData } = useAuth();
  const queryClient = useQueryClient();
  const activeOrg = organizations.find((o) => o.id === activeOrgId) ?? null;

  const [name, setName] = useState(activeOrg?.name ?? "");
  const [description, setDescription] = useState(activeOrg?.description ?? "");
  const [allowGuestInvites, setAllowGuestInvites] = useState(true);
  const [requireMfaOidc, setRequireMfaOidc] = useState(false);
  const [newOwnerUserId, setNewOwnerUserId] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data: settingsData, isLoading } = useQuery({
    queryKey: ["org-settings", activeOrgId],
    queryFn: () => taskflowApi.getOrgSettings(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  const { data: membersData } = useQuery({
    queryKey: ["org-members-transfer", activeOrgId],
    queryFn: () => taskflowApi.listOrgMembers(activeOrgId!, { page: 1 }),
    enabled: Boolean(activeOrgId && (activeRole === "ORG_OWNER" || isSuperAdmin)),
  });

  useEffect(() => {
    if (activeOrg) {
      setName(activeOrg.name);
      setDescription(activeOrg.description ?? "");
    }
  }, [activeOrg]);

  useEffect(() => {
    if (settingsData) {
      setAllowGuestInvites(settingsData.allow_guest_invites);
      setRequireMfaOidc(settingsData.require_mfa_oidc);
    }
  }, [settingsData]);

  const saveMutation = useMutation({
    mutationFn: async () => {
      await taskflowApi.updateOrganization(activeOrgId!, {
        name: name.trim(),
        description: description.trim(),
      });
      await taskflowApi.updateOrgSettings(activeOrgId!, {
        allow_guest_invites: allowGuestInvites,
        require_mfa_oidc: requireMfaOidc,
      });
    },
    onSuccess: async () => {
      setError(null);
      setFeedback("Organization settings saved.");
      await refreshSessionData();
      queryClient.invalidateQueries({ queryKey: ["org-settings", activeOrgId] });
    },
    onError: (err) => {
      setFeedback(null);
      setError(err instanceof ApiRequestError ? err.message : "Failed to save settings.");
    },
  });

  const transferMutation = useMutation({
    mutationFn: () => taskflowApi.transferOwnership(activeOrgId!, newOwnerUserId),
    onSuccess: async () => {
      setError(null);
      setFeedback("Organization ownership transferred.");
      await refreshSessionData();
      queryClient.invalidateQueries({ queryKey: ["org-members-transfer", activeOrgId] });
    },
    onError: (err) => {
      setFeedback(null);
      setError(err instanceof ApiRequestError ? err.message : "Ownership transfer failed.");
    },
  });

  if (!activeOrgId) {
    return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  }

  function handleSave(e: FormEvent) {
    e.preventDefault();
    saveMutation.mutate();
  }

  const eligibleOwners =
    membersData?.items.filter((m) => m.role !== "GUEST" && m.role !== "ORG_OWNER" && m.status === "ACTIVE") ??
    [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Organization Settings</h1>
        <p className="text-sm text-muted-foreground">
          Manage tenant profile, guest invitation policies, and ownership controls.
        </p>
      </div>

      {error && (
        <div className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </div>
      )}
      {feedback && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200">
          {feedback}
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle>General & Security Policies</CardTitle>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <p className="text-sm text-muted-foreground">Loading settings...</p>
          ) : (
            <form onSubmit={handleSave} className="space-y-4">
              <div className="space-y-1.5">
                <label htmlFor="org-name" className="text-sm font-medium">
                  Organization Name
                </label>
                <Input
                  id="org-name"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="org-desc" className="text-sm font-medium">
                  Description
                </label>
                <Input
                  id="org-desc"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </div>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={allowGuestInvites}
                  onChange={(e) => setAllowGuestInvites(e.target.checked)}
                />
                Allow external client guest invitations
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={requireMfaOidc}
                  onChange={(e) => setRequireMfaOidc(e.target.checked)}
                />
                Enforce MFA policy for future OIDC logins
              </label>
              <Button type="submit" disabled={saveMutation.isPending}>
                {saveMutation.isPending ? "Saving..." : "Save Settings"}
              </Button>
            </form>
          )}
        </CardContent>
      </Card>

      {(activeRole === "ORG_OWNER" || isSuperAdmin) && (
        <Card className="border-amber-200 dark:border-amber-800/70">
          <CardHeader>
            <CardTitle className="text-base">Transfer Organization Ownership</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-muted-foreground">
              Transfer primary `ORG_OWNER` control to another active internal organization member.
            </p>
            <div className="flex flex-wrap gap-3">
              <select
                value={newOwnerUserId}
                onChange={(e) => setNewOwnerUserId(e.target.value)}
                className="min-w-[240px] rounded-md border border-input bg-card px-3 py-1.5 text-sm text-foreground"
              >
                <option value="">Select eligible member...</option>
                {eligibleOwners.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.full_name} ({m.email}) — {m.role}
                  </option>
                ))}
              </select>
              <Button
                variant="outline"
                disabled={!newOwnerUserId || transferMutation.isPending}
                onClick={() => transferMutation.mutate()}
              >
                {transferMutation.isPending ? "Transferring..." : "Transfer Ownership"}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
