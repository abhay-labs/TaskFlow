import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AuthShell } from "@/features/auth/AuthShell";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [devToken, setDevToken] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setDevToken(null);
    setSubmitting(true);
    try {
      const res = await taskflowApi.forgotPassword(email.trim());
      setMessage(res.message);
      if (res.reset_token) setDevToken(res.reset_token);
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : "Request failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      title="Forgot your password?"
      subtitle="Enter your email address to receive a time-limited reset token."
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
          <div className="space-y-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200">
            <p>{message}</p>
            {devToken && (
              <p className="text-xs">
                Dev reset token:{" "}
                <Link
                  to={`/reset-password?token=${encodeURIComponent(devToken)}`}
                  className="font-mono font-semibold underline"
                >
                  Open Reset Password
                </Link>
              </p>
            )}
          </div>
        )}
        <div className="space-y-1.5">
          <label htmlFor="forgot-email" className="text-sm font-medium text-foreground">
            Email Address
          </label>
          <Input
            id="forgot-email"
            type="email"
            required
            placeholder="name@company.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <Button type="submit" className="w-full" loading={submitting}>
          {submitting ? "Sending..." : "Send reset link"}
        </Button>
      </form>
    </AuthShell>
  );
}
