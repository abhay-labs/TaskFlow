import { FormEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function ProfileSessionsPage() {
  const { user, refreshSessionData, logout } = useAuth();
  const queryClient = useQueryClient();

  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [jobTitle, setJobTitle] = useState(user?.job_title ?? "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user) {
      setFullName(user.full_name);
      setJobTitle(user.job_title ?? "");
    }
  }, [user]);

  const { data: sessions = [], isLoading: sessionsLoading } = useQuery({
    queryKey: ["my-sessions"],
    queryFn: () => taskflowApi.listSessions(),
  });

  const updateProfileMutation = useMutation({
    mutationFn: () =>
      taskflowApi.updateMe({
        full_name: fullName.trim(),
        job_title: jobTitle.trim(),
      }),
    onSuccess: async () => {
      setError(null);
      setFeedback("Profile updated.");
      await refreshSessionData();
    },
    onError: (err) => setError(err instanceof ApiRequestError ? err.message : "Update failed."),
  });

  const changePasswordMutation = useMutation({
    mutationFn: () => taskflowApi.changePassword(currentPassword, newPassword),
    onSuccess: async () => {
      setCurrentPassword("");
      setNewPassword("");
      setError(null);
      setFeedback("Password updated. Please sign in again.");
      await logout();
    },
    onError: (err) => setError(err instanceof ApiRequestError ? err.message : "Password change failed."),
  });

  const revokeMutation = useMutation({
    mutationFn: (sessionId: string) => taskflowApi.revokeSession(sessionId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["my-sessions"] });
    },
  });

  function handleProfile(e: FormEvent) {
    e.preventDefault();
    updateProfileMutation.mutate();
  }

  function handlePassword(e: FormEvent) {
    e.preventDefault();
    changePasswordMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Profile & Security Sessions</h1>
        <p className="text-sm text-muted-foreground">
          Update your profile details, rotate credentials, and revoke active devices.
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

      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">User Profile</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleProfile} className="space-y-3">
              <Input value={user?.email ?? ""} disabled />
              <Input
                required
                minLength={2}
                placeholder="Full Name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
              />
              <Input
                placeholder="Job Title"
                value={jobTitle}
                onChange={(e) => setJobTitle(e.target.value)}
              />
              <Button type="submit" disabled={updateProfileMutation.isPending}>
                Save Profile
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Change Password</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handlePassword} className="space-y-3">
              <Input
                required
                type="password"
                placeholder="Current Password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
              />
              <Input
                required
                type="password"
                minLength={8}
                placeholder="New Password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
              <Button type="submit" disabled={changePasswordMutation.isPending}>
                Update Password
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Active & Recent Sessions</CardTitle>
        </CardHeader>
        <CardContent>
          {sessionsLoading ? (
            <p className="text-sm text-muted-foreground">Loading sessions...</p>
          ) : (
            <div className="space-y-2">
              {sessions.map((s) => (
                <div
                  key={s.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2 text-xs"
                >
                  <div>
                    <p className="font-medium">{s.user_agent || "API / Browser Client"}</p>
                    <p className="text-muted-foreground">
                      IP: {s.ip_address || "unknown"} • Expires{" "}
                      {new Date(s.expires_at).toLocaleString()}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={s.revoked_at ? "secondary" : "success"}>
                      {s.revoked_at ? "REVOKED" : "ACTIVE"}
                    </Badge>
                    {!s.revoked_at && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => revokeMutation.mutate(s.id)}
                      >
                        Revoke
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
