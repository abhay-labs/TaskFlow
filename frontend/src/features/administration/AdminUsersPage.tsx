import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { taskflowApi } from "@/services/taskflow-api";

export function AdminUsersPage() {
  const { user: currentUser, refreshSessionData } = useAuth();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  const { data: usersData, isLoading: usersLoading } = useQuery({
    queryKey: ["admin-global-users", search, page],
    queryFn: () => taskflowApi.listGlobalUsers({ q: search.trim() || undefined, page, page_size: 20 }),
  });

  const { data: orgs = [], isLoading: orgsLoading } = useQuery({
    queryKey: ["admin-all-orgs"],
    queryFn: () => taskflowApi.listOrganizations(),
  });

  const toggleUserMutation = useMutation({
    mutationFn: ({ userId, isActive }: { userId: string; isActive: boolean }) =>
      taskflowApi.updateUserStatus(userId, isActive),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin-global-users"] });
    },
  });

  const toggleOrgMutation = useMutation({
    mutationFn: ({ orgId, status }: { orgId: string; status: "ACTIVE" | "SUSPENDED" }) =>
      taskflowApi.updateOrganizationStatus(orgId, status),
    onSuccess: async () => {
      queryClient.invalidateQueries({ queryKey: ["admin-all-orgs"] });
      await refreshSessionData();
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Global Platform Administration</h1>
        <p className="text-sm text-muted-foreground">
          Super Admin control over user accounts and organization activation states.
        </p>
      </div>

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
          <CardTitle className="text-base">Registered Users ({usersData?.total ?? 0})</CardTitle>
          <div className="relative">
            <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              placeholder="Search email or name..."
              className="w-64 pl-8"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
            />
          </div>
        </CardHeader>
        <CardContent>
          {usersLoading ? (
            <p className="text-sm text-muted-foreground">Loading users...</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b text-xs uppercase text-muted-foreground">
                    <th className="py-2 pr-4">User</th>
                    <th className="py-2 pr-4">Provider</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {usersData?.items.map((u) => (
                    <tr key={u.id}>
                      <td className="py-2 pr-4">
                        <p className="font-medium">
                          {u.full_name}{" "}
                          {u.is_superadmin && <Badge variant="success">SUPER_ADMIN</Badge>}
                        </p>
                        <p className="text-xs text-muted-foreground">{u.email}</p>
                      </td>
                      <td className="py-2 pr-4 font-mono text-xs">{u.auth_provider}</td>
                      <td className="py-2 pr-4">
                        <Badge variant={u.is_active ? "success" : "destructive"}>
                          {u.is_active ? "ACTIVE" : "DEACTIVATED"}
                        </Badge>
                      </td>
                      <td className="py-2 text-right">
                        {u.id !== currentUser?.id && (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() =>
                              toggleUserMutation.mutate({ userId: u.id, isActive: !u.is_active })
                            }
                          >
                            {u.is_active ? "Deactivate" : "Activate"}
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Organizations ({orgs.length})</CardTitle>
        </CardHeader>
        <CardContent>
          {orgsLoading ? (
            <p className="text-sm text-muted-foreground">Loading organizations...</p>
          ) : (
            <div className="space-y-2">
              {orgs.map((o) => (
                <div
                  key={o.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2 text-sm"
                >
                  <div>
                    <p className="font-medium">{o.name}</p>
                    <p className="font-mono text-xs text-muted-foreground">{o.slug}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={o.status === "ACTIVE" ? "success" : "destructive"}>
                      {o.status}
                    </Badge>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        toggleOrgMutation.mutate({
                          orgId: o.id,
                          status: o.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE",
                        })
                      }
                    >
                      {o.status === "ACTIVE" ? "Suspend" : "Activate"}
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
