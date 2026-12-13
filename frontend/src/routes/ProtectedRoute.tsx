import { ShieldAlert } from "lucide-react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/features/auth/AuthContext";

interface ProtectedRouteProps {
  requireSuperAdmin?: boolean;
  disallowGuest?: boolean;
  requiredPermission?: string;
}

export function ProtectedRoute({
  requireSuperAdmin = false,
  disallowGuest = false,
  requiredPermission,
}: ProtectedRouteProps) {
  const { isLoading, isAuthenticated, isSuperAdmin, isGuest, hasOrgPermission } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-background px-4 text-sm text-muted-foreground">
        <div className="w-full max-w-sm space-y-2.5 rounded-xl border border-border bg-card p-6 shadow-card">
          <Skeleton className="h-5 w-36" />
          <Skeleton className="h-3.5 w-full" />
          <Skeleton className="h-3.5 w-2/3" />
          <p className="pt-2 text-xs text-muted-foreground">Loading workspace session...</p>
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  if (requireSuperAdmin && !isSuperAdmin) {
    return <AccessDenied message="Super Admin privileges are required to view this area." />;
  }

  if (disallowGuest && isGuest) {
    return <Navigate to="/guest/projects" replace />;
  }

  if (requiredPermission && !hasOrgPermission(requiredPermission)) {
    return (
      <AccessDenied
        message={`Your current organization role does not grant permission (${requiredPermission}).`}
      />
    );
  }

  return <Outlet />;
}

function AccessDenied({ message }: { message: string }) {
  return (
    <div className="mx-auto max-w-xl py-10">
      <Card className="border-destructive/30">
        <CardHeader className="flex flex-row items-center gap-2.5">
          <ShieldAlert className="h-5 w-5 text-destructive" />
          <CardTitle className="text-base text-destructive">Access Restricted</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">{message}</p>
        </CardContent>
      </Card>
    </div>
  );
}
