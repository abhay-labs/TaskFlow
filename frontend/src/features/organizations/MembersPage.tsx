import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

export function MembersPage() {
  const { activeOrgId, hasOrgPermission } = useAuth();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState<string | null>(null);

  const canManage = hasOrgPermission("org:manage_members");

  const { data, isLoading } = useQuery({
    queryKey: ["org-members", activeOrgId, search, roleFilter, page],
    queryFn: () =>
      taskflowApi.listOrgMembers(activeOrgId!, {
        q: search.trim() || undefined,
        role: roleFilter || undefined,
        page,
      }),
    enabled: Boolean(activeOrgId),
  });

  const updateMutation = useMutation({
    mutationFn: ({ membershipId, role, status }: { membershipId: string; role?: string; status?: string }) =>
      taskflowApi.updateOrgMember(activeOrgId!, membershipId, { role, status }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["org-members", activeOrgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiRequestError ? err.message : "Failed to update member.");
    },
  });

  const removeMutation = useMutation({
    mutationFn: (membershipId: string) => taskflowApi.removeOrgMember(activeOrgId!, membershipId),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["org-members", activeOrgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiRequestError ? err.message : "Failed to remove member.");
    },
  });

  if (!activeOrgId) {
    return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Organization Members</h1>
        <p className="text-sm text-muted-foreground">
          Internal directory and role assignments for this tenant.
        </p>
      </div>

      {error && (
        <div className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </div>
      )}

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
          <CardTitle className="text-base">Directory ({data?.total ?? 0})</CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input
                placeholder="Search name or email..."
                className="w-60 pl-8"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
              />
            </div>
            <select
              value={roleFilter}
              onChange={(e) => {
                setRoleFilter(e.target.value);
                setPage(1);
              }}
              className="h-9 rounded-md border border-input bg-card px-2.5 text-sm text-foreground"
            >
              <option value="">All roles</option>
              <option value="ORG_OWNER">ORG_OWNER</option>
              <option value="ORG_ADMIN">ORG_ADMIN</option>
              <option value="MEMBER">MEMBER</option>
              <option value="GUEST">GUEST</option>
            </select>
          </div>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <p className="text-sm text-muted-foreground">Loading organization members...</p>
          ) : !data || data.items.length === 0 ? (
            <p className="text-sm text-muted-foreground">No matching organization members found.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b text-xs uppercase text-muted-foreground">
                    <th className="py-2 pr-4">Member</th>
                    <th className="py-2 pr-4">Role</th>
                    <th className="py-2 pr-4">Status</th>
                    {canManage && <th className="py-2 text-right">Actions</th>}
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {data.items.map((m) => (
                    <tr key={m.id}>
                      <td className="py-2.5 pr-4">
                        <p className="font-medium">{m.full_name}</p>
                        <p className="text-xs text-muted-foreground">{m.email}</p>
                      </td>
                      <td className="py-2.5 pr-4">
                        {canManage && m.role !== "ORG_OWNER" ? (
                          <select
                            aria-label={`Role for ${m.email}`}
                            value={m.role}
                            onChange={(e) =>
                              updateMutation.mutate({ membershipId: m.id, role: e.target.value })
                            }
                            className="rounded border border-input bg-card px-2 py-1 text-xs text-foreground"
                          >
                            <option value="ORG_ADMIN">ORG_ADMIN</option>
                            <option value="MEMBER">MEMBER</option>
                            <option value="GUEST">GUEST</option>
                          </select>
                        ) : (
                          <Badge variant={m.role === "GUEST" ? "secondary" : "default"}>
                            {m.role}
                          </Badge>
                        )}
                      </td>
                      <td className="py-2.5 pr-4">
                        <Badge variant={m.status === "ACTIVE" ? "success" : "destructive"}>
                          {m.status}
                        </Badge>
                      </td>
                      {canManage && (
                        <td className="py-2.5 text-right">
                          {m.role !== "ORG_OWNER" && (
                            <div className="inline-flex items-center gap-2">
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() =>
                                  updateMutation.mutate({
                                    membershipId: m.id,
                                    status: m.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE",
                                  })
                                }
                              >
                                {m.status === "ACTIVE" ? "Suspend" : "Activate"}
                              </Button>
                              <Button
                                size="sm"
                                variant="outline"
                                aria-label={`Remove ${m.email}`}
                                onClick={() => removeMutation.mutate(m.id)}
                              >
                                <Trash2 className="h-3.5 w-3.5 text-destructive" />
                              </Button>
                            </div>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {data && data.total > data.page_size && (
            <div className="mt-4 flex items-center justify-between border-t pt-3 text-xs text-muted-foreground">
              <span>
                Page {page} of {Math.ceil(data.total / data.page_size)}
              </span>
              <div className="flex gap-2">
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
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
