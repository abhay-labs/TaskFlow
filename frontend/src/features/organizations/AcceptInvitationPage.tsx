import { FormEvent, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { AuthShell } from "@/features/auth/AuthShell";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function AcceptInvitationPage() {
  const [searchParams] = useSearchParams();
  const type = searchParams.get("type") === "project" ? "project" : "org";
  const token = searchParams.get("token") ?? "";

  const { isAuthenticated, user, setSessionFromToken, refreshSessionData } = useAuth();
  const navigate = useNavigate();

  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const { data: projectPreview, isLoading: previewLoading, error: previewErr } = useQuery({
    queryKey: ["project-invite-preview", token],
    queryFn: () => taskflowApi.previewProjectInvitation(token),
    enabled: Boolean(token && type === "project"),
    retry: false,
  });

  async function handleAcceptSignedIn() {
    setError(null);
    setSubmitting(true);
    try {
      if (type === "project") {
        const res = await taskflowApi.acceptProjectInvitation(token);
        await refreshSessionData();
        setSuccessMsg(`Joined ${res.project_name} as ${res.role}.`);
        setTimeout(() => navigate(res.role === "GUEST" ? "/guest/projects" : "/projects"), 800);
      } else {
        const res = await taskflowApi.acceptOrgInvitation(token);
        await refreshSessionData();
        setSuccessMsg(`Joined ${res.organization_name} as ${res.role}.`);
        setTimeout(() => navigate(res.role === "GUEST" ? "/guest/projects" : "/overview"), 800);
      }
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : "Unable to accept invitation.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleGuestRegisterAccept(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const tokRes = await taskflowApi.acceptAndRegisterProjectInvitation(token, {
        full_name: fullName.trim(),
        password,
      });
      await setSessionFromToken(tokRes);
      navigate("/guest/projects", { replace: true });
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : "Failed to complete registration.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      title={type === "project" ? "Project Collaboration Invitation" : "Organization Invitation"}
      subtitle="Verify your invitation details to join the TaskFlow workspace."
      footer={
        <Link to="/login" className="font-medium text-primary hover:underline">
          Back to Sign in
        </Link>
      }
    >
      <div className="space-y-4">
        {!token && <p className="text-sm text-destructive">Missing invitation token in link.</p>}

        {error && (
          <div
            role="alert"
            className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          >
            {error}
          </div>
        )}
        {successMsg && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200">
            {successMsg}
          </div>
        )}

        {type === "project" && previewLoading && (
          <p className="text-sm text-muted-foreground">Validating invitation token...</p>
        )}

        {type === "project" && previewErr && (
          <p className="text-sm text-destructive">Invitation not found or invalid.</p>
        )}

        {type === "project" && projectPreview && (
          <div className="space-y-2 rounded-lg border border-border bg-muted/40 p-3.5 text-sm">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-foreground">
                {projectPreview.project_key} — {projectPreview.project_name}
              </span>
              <Badge>{projectPreview.role}</Badge>
            </div>
            <p className="text-xs text-muted-foreground">
              Organization: {projectPreview.organization_name}
            </p>
            <p className="text-xs text-muted-foreground">
              Invited email:{" "}
              <span className="font-medium text-foreground">{projectPreview.invited_email}</span>
            </p>
            {(projectPreview.expired ||
              projectPreview.already_accepted ||
              projectPreview.revoked) && (
              <p className="text-xs font-medium text-destructive">
                This invitation is no longer active (
                {projectPreview.already_accepted
                  ? "already accepted"
                  : projectPreview.revoked
                    ? "revoked"
                    : "expired"}
                ).
              </p>
            )}
          </div>
        )}

        {token &&
        type === "project" &&
        projectPreview &&
        !projectPreview.account_exists &&
        !isAuthenticated ? (
          <form onSubmit={handleGuestRegisterAccept} className="space-y-3">
            <p className="text-sm text-muted-foreground">
              Complete your account setup to access the shared project.
            </p>
            <Input
              required
              minLength={2}
              placeholder="Your Full Name"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
            />
            <Input
              required
              minLength={8}
              type="password"
              placeholder="Create Password (8+ chars, letter + digit)"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <Button type="submit" className="w-full" loading={submitting}>
              {submitting ? "Creating guest account..." : "Create Account & Accept"}
            </Button>
          </form>
        ) : token && isAuthenticated ? (
          <div className="space-y-3">
            <p className="text-sm text-muted-foreground">
              Signed in as <span className="font-medium text-foreground">{user?.email}</span>.
            </p>
            <Button className="w-full" onClick={handleAcceptSignedIn} loading={submitting}>
              {submitting ? "Accepting..." : "Accept Invitation"}
            </Button>
          </div>
        ) : token ? (
          <div className="space-y-3 text-sm">
            <p className="text-muted-foreground">
              Sign in with your invited email account to accept this workspace invitation.
            </p>
            <Link
              to="/login"
              state={{
                from: `/invitations/accept?type=${type}&token=${encodeURIComponent(token)}`,
              }}
            >
              <Button className="w-full">Sign in to Accept</Button>
            </Link>
          </div>
        ) : null}
      </div>
    </AuthShell>
  );
}
