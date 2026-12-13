import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { AuthShell } from "@/features/auth/AuthShell";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function RegisterPage() {
  const { setSessionFromToken } = useAuth();
  const navigate = useNavigate();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (password.length < 8 || !/[a-zA-Z]/.test(password) || !/\d/.test(password)) {
      setError("Password must be at least 8 characters and include a letter and a digit.");
      return;
    }
    setSubmitting(true);
    try {
      const tokenRes = await taskflowApi.register({
        email: email.trim(),
        full_name: fullName.trim(),
        password,
        job_title: jobTitle.trim() || undefined,
      });
      await setSessionFromToken(tokenRes);
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : "Registration failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      title="Create your TaskFlow account"
      subtitle="Register an account to accept workspace invitations or access shared portals."
      footer={
        <>
          Already registered?{" "}
          <Link to="/login" className="font-medium text-primary hover:underline">
            Sign in
          </Link>
        </>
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
        <div className="space-y-1.5">
          <label htmlFor="reg-name" className="text-sm font-medium text-foreground">
            Full Name
          </label>
          <Input
            id="reg-name"
            required
            minLength={2}
            placeholder="Alex Morgan"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor="reg-email" className="text-sm font-medium text-foreground">
            Work Email
          </label>
          <Input
            id="reg-email"
            type="email"
            required
            placeholder="alex@company.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor="reg-title" className="text-sm font-medium text-foreground">
            Job Title (optional)
          </label>
          <Input
            id="reg-title"
            placeholder="Staff Engineer"
            value={jobTitle}
            onChange={(e) => setJobTitle(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor="reg-password" className="text-sm font-medium text-foreground">
            Password
          </label>
          <Input
            id="reg-password"
            type="password"
            required
            minLength={8}
            placeholder="At least 8 chars with letter + number"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        <Button type="submit" className="w-full" loading={submitting}>
          {submitting ? "Creating account..." : "Create account"}
        </Button>
      </form>
    </AuthShell>
  );
}
