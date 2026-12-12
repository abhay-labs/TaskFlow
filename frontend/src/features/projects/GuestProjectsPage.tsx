import { useQuery } from "@tanstack/react-query";
import { ArrowRight, FolderKanban, Lock } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { taskflowApi } from "@/services/taskflow-api";

export function GuestProjectsPage() {
  const { data: projects = [], isLoading } = useQuery({
    queryKey: ["my-assigned-projects"],
    queryFn: () => taskflowApi.getMyAssignedProjects(),
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Shared Projects</h1>
        <p className="text-sm text-muted-foreground">
          Projects you have been explicitly invited to collaborate on.
        </p>
      </div>

      <Card className="border-amber-200 bg-amber-50/50">
        <CardContent className="flex items-start gap-3 py-4 text-sm text-amber-900">
          <Lock className="mt-0.5 h-4 w-4 shrink-0" />
          <p>
            <strong>External Guest Scope:</strong> Organization directories, teams, audit logs,
            internal-only comments, and unassigned projects remain strictly restricted by backend
            authorization.
          </p>
        </CardContent>
      </Card>

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading assigned projects...</p>
      ) : projects.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            You do not have any assigned projects yet.
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {projects.map((p) => (
            <Card key={p.id}>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between">
                  <CardTitle className="flex items-center gap-2 text-base">
                    <FolderKanban className="h-4 w-4 text-primary" />
                    <span className="font-mono text-xs text-primary">{p.key}</span>
                    {p.name}
                  </CardTitle>
                  <Badge variant="secondary">{p.my_project_role}</Badge>
                </div>
              </CardHeader>
              <CardContent className="space-y-3 text-xs text-muted-foreground">
                <p>Organization: {p.organization_name}</p>
                <div className="flex flex-wrap gap-1 pt-1">
                  {p.my_permissions.map((perm) => (
                    <Badge key={perm} variant="outline">
                      {perm}
                    </Badge>
                  ))}
                </div>
                <div className="pt-2">
                  <Link to={`/projects/${p.id}/issues?org=${encodeURIComponent(p.organization_id)}`}>
                    <Button size="sm" variant="outline">
                      Open Shared Issues
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Button>
                  </Link>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
