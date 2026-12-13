import { FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AuthShell } from "@/features/auth/AuthShell";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const [token, setToken] = useState(searchParams.get("token") ?? "");
  const [newPassword, setNewPassword] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    if (newPassword.length < 8 || !/[a-zA-Z]/.test(newPassword) || !/\d/.test(newPassword)) {
      setError("Password must be at least 8 characters with a letter and a digit.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await taskflowApi.resetPassword(token.trim(), newPassword);
      setMessage(res.message);
      setTimeout(() => navigate("/login"), 1200);
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : "Reset failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      title="Reset password"
      subtitle="Provide your reset token and choose a strong new password."
      footer={
        <Link to="/login" className="font-medium text-primary hover:underline">
          Back to Sign in
        </Link>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && (
          <div
            role="alert"
            className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          >
            {error}
          </div>
        )}
        {message && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200">
            {message} Redirecting to login...
          </div>
        )}
        <div className="space-y-1.5">
          <label htmlFor="reset-token" className="text-sm font-medium text-foreground">
            Reset Token
          </label>
          <Input
            id="reset-token"
            required
            placeholder="Paste reset token"
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor="reset-password" className="text-sm font-medium text-foreground">
            New Password
          </label>
          <Input
            id="reset-password"
            type="password"
            required
            minLength={8}
            placeholder="8+ chars with letter and digit"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
        </div>
        <Button type="submit" className="w-full" loading={submitting}>
          {submitting ? "Updating password..." : "Reset password"}
        </Button>
      </form>
    </AuthShell>
  );
}
