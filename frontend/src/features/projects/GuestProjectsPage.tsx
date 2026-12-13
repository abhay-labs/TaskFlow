import { useQuery } from "@tanstack/react-query";
import { ArrowRight, FolderKanban, Lock } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, PageHeader } from "@/components/ui/feedback";
import { CardSkeleton } from "@/components/ui/skeleton";
import { taskflowApi } from "@/services/taskflow-api";

export function GuestProjectsPage() {
  const { data: projects = [], isLoading } = useQuery({
    queryKey: ["my-assigned-projects"],
    queryFn: () => taskflowApi.getMyAssignedProjects(),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Shared Projects"
        description="Projects you have been explicitly invited to collaborate on."
      />

      <Card className="border-amber-200 bg-amber-50/60 dark:border-amber-800/70 dark:bg-amber-950/35">
        <CardContent className="flex items-start gap-3 py-4 text-sm text-amber-900 dark:text-amber-200">
          <Lock className="mt-0.5 h-4 w-4 shrink-0" />
          <p>
            <strong>External Guest Scope:</strong> Organization directories, teams, audit logs,
            internal-only comments, and unassigned projects remain strictly restricted by backend
            authorization.
          </p>
        </CardContent>
      </Card>

      {isLoading ? (
        <CardSkeleton count={2} />
      ) : projects.length === 0 ? (
        <EmptyState
          title="No assigned projects yet"
          description="Ask a project lead or administrator to invite your email to a shared project."
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {projects.map((p) => (
            <Card key={p.id}>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="flex items-center gap-2 text-base">
                    <FolderKanban className="h-4 w-4 text-primary" />
                    <span className="rounded bg-primary/10 px-1.5 py-0.5 font-mono text-xs text-primary">
                      {p.key}
                    </span>
                    <span className="truncate">{p.name}</span>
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
