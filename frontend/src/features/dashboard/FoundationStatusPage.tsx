import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Database, HardDrive, Loader2, RefreshCw, Server, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/feedback";
import { foundationService } from "@/services/foundation-service";

function StatusBadge({ ok, label }: { ok: boolean; label: string }) {
  return (
    <Badge variant={ok ? "success" : "destructive"}>
      {ok ? <CheckCircle2 className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}
      {label}
    </Badge>
  );
}

export function FoundationStatusPage() {
  const liveQuery = useQuery({
    queryKey: ["foundation", "live"],
    queryFn: () => foundationService.getLiveness(),
  });

  const readyQuery = useQuery({
    queryKey: ["foundation", "ready"],
    queryFn: () => foundationService.getReadiness(),
  });

  const statusQuery = useQuery({
    queryKey: ["foundation", "status"],
    queryFn: () => foundationService.getStatus(),
  });

  const refetchAll = () => {
    liveQuery.refetch();
    readyQuery.refetch();
    statusQuery.refetch();
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="System Connectivity & Readiness"
        description="Live verification of React frontend, FastAPI backend, PostgreSQL, Redis, and MinIO S3 storage."
        actions={
          <Button variant="outline" size="sm" onClick={refetchAll}>
            <RefreshCw className="h-3.5 w-3.5" />
            Re-check
          </Button>
        }
      />

      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="flex items-center gap-2">
              <Server className="h-4 w-4 text-primary" />
              FastAPI Backend
            </CardTitle>
            {liveQuery.isLoading ? (
              <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
            ) : (
              <StatusBadge
                ok={liveQuery.data?.data.status === "alive"}
                label={liveQuery.data?.data.status ?? "offline"}
              />
            )}
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            Environment: {statusQuery.data?.data.env ?? "unavailable"} · Version:{" "}
            {statusQuery.data?.data.version ?? "—"}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="flex items-center gap-2">
              <Database className="h-4 w-4 text-primary" />
              PostgreSQL & Redis
            </CardTitle>
            {readyQuery.isLoading ? (
              <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
            ) : (
              <StatusBadge
                ok={
                  readyQuery.data?.data.checks.database === "ok" &&
                  readyQuery.data?.data.checks.redis === "ok"
                }
                label={
                  readyQuery.data?.data.checks.database === "ok" &&
                  readyQuery.data?.data.checks.redis === "ok"
                    ? "connected"
                    : "degraded"
                }
              />
            )}
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            DB: {readyQuery.data?.data.checks.database ?? "—"} · Redis:{" "}
            {readyQuery.data?.data.checks.redis ?? "—"}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="flex items-center gap-2">
              <HardDrive className="h-4 w-4 text-primary" />
              Object Storage (MinIO)
            </CardTitle>
            {readyQuery.isLoading ? (
              <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
            ) : (
              <StatusBadge
                ok={readyQuery.data?.data.checks.storage === "ok"}
                label={readyQuery.data?.data.checks.storage ?? "unreachable"}
              />
            )}
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            Backend: {statusQuery.data?.data.storage_backend ?? "s3-compatible"}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
