import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { taskflowApi } from "@/services/taskflow-api";

export function AuditLogsPage() {
  const { activeOrgId } = useAuth();
  const [actionFilter, setActionFilter] = useState("");
  const [page, setPage] = useState(1);

  const { data, isLoading } = useQuery({
    queryKey: ["org-audit-logs", activeOrgId, actionFilter, page],
    queryFn: () =>
      taskflowApi.listAuditLogs(activeOrgId!, {
        action: actionFilter.trim() || undefined,
        page,
      }),
    enabled: Boolean(activeOrgId),
  });

  if (!activeOrgId) {
    return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Audit Logs</h1>
        <p className="text-sm text-muted-foreground">
          Append-only security event stream scoped strictly to this tenant.
        </p>
      </div>

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
          <CardTitle className="text-base">Security Events ({data?.total ?? 0})</CardTitle>
          <Input
            placeholder="Filter by action (e.g. TEAM_CREATED)"
            className="w-72"
            value={actionFilter}
            onChange={(e) => {
              setActionFilter(e.target.value);
              setPage(1);
            }}
          />
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <p className="text-sm text-muted-foreground">Loading audit events...</p>
          ) : !data || data.items.length === 0 ? (
            <p className="text-sm text-muted-foreground">No matching audit events recorded.</p>
          ) : (
            <div className="space-y-2">
              {data.items.map((evt) => (
                <div
                  key={evt.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2 text-xs"
                >
                  <div>
                    <p className="font-mono font-semibold text-foreground">{evt.action}</p>
                    <p className="text-muted-foreground">
                      Actor: {evt.actor_email ?? "system"} • {evt.resource_type}
                      {evt.resource_id ? ` (${evt.resource_id})` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={evt.outcome === "SUCCESS" ? "success" : "destructive"}>
                      {evt.outcome}
                    </Badge>
                    <span className="text-muted-foreground">
                      {new Date(evt.created_at).toLocaleString()}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}

          {data && data.total > data.page_size && (
            <div className="mt-4 flex justify-end gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
              >
                Previous
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={page * data.page_size >= data.total}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
