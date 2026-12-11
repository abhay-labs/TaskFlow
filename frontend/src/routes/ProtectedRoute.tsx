import { Navigate, Outlet, useLocation } from "react-router-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-muted-foreground">
        Loading workspace session...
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
        <CardHeader>
          <CardTitle className="text-destructive">Access Restricted</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">{message}</p>
        </CardContent>
      </Card>
    </div>
  );
}
