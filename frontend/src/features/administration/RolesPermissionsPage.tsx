import { useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/features/auth/AuthContext";
import { taskflowApi } from "@/services/taskflow-api";

export function RolesPermissionsPage() {
  const { activeOrgId } = useAuth();

  const { data, isLoading } = useQuery({
    queryKey: ["org-permissions", activeOrgId],
    queryFn: () => taskflowApi.getOrgPermissions(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  if (!activeOrgId) {
    return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Roles & RBAC Permission Matrix</h1>
        <p className="text-sm text-muted-foreground">
          Backend-enforced organization and project role definitions.
        </p>
      </div>

      {isLoading || !data ? (
        <p className="text-sm text-muted-foreground">Loading RBAC matrix...</p>
      ) : (
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <ShieldCheck className="h-4 w-4 text-primary" />
                Your Active Effective Role: {data.my_role}
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-wrap gap-1.5">
              {data.my_permissions.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No organization-wide directory permissions granted.
                </p>
              ) : (
                data.my_permissions.map((p) => (
                  <Badge key={p} variant="default">
                    {p}
                  </Badge>
                ))
              )}
            </CardContent>
          </Card>

          <div className="grid gap-6 md:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Organization Roles</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                {data.org_roles.map((entry) => (
                  <div key={entry.role} className="space-y-1.5 border-b pb-3 last:border-b-0">
                    <p className="text-sm font-semibold">{entry.role}</p>
                    <div className="flex flex-wrap gap-1">
                      {entry.permissions.length === 0 ? (
                        <span className="text-xs text-muted-foreground">
                          Assigned project scope only
                        </span>
                      ) : (
                        entry.permissions.map((perm) => (
                          <Badge key={perm} variant="secondary">
                            {perm}
                          </Badge>
                        ))
                      )}
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Project Roles</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                {data.project_roles.map((entry) => (
                  <div key={entry.role} className="space-y-1.5 border-b pb-3 last:border-b-0">
                    <p className="text-sm font-semibold">{entry.role}</p>
                    <div className="flex flex-wrap gap-1">
                      {entry.permissions.map((perm) => (
                        <Badge key={perm} variant="outline">
                          {perm}
                        </Badge>
                      ))}
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
