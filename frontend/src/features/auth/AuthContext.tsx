import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  refreshAccessToken,
  registerUnauthorizedHandler,
  setAccessToken,
} from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";
import type {
  OrganizationRead,
  TokenResponse,
  UserOrgMembershipRead,
  UserRead,
} from "@/types/stage2";

interface AuthContextValue {
  user: UserRead | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  memberships: UserOrgMembershipRead[];
  organizations: OrganizationRead[];
  activeOrgId: string | null;
  activeMembership: UserOrgMembershipRead | null;
  activeRole: string | null;
  isGuest: boolean;
  isSuperAdmin: boolean;
  hasOrgPermission: (permission: string) => boolean;
  switchOrganization: (orgId: string) => void;
  setSessionFromToken: (tokenRes: TokenResponse) => Promise<void>;
  refreshSessionData: () => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [user, setUser] = useState<UserRead | null>(null);
  const [memberships, setMemberships] = useState<UserOrgMembershipRead[]>([]);
  const [organizations, setOrganizations] = useState<OrganizationRead[]>([]);
  const [activeOrgId, setActiveOrgId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const loadWorkspaceContext = useCallback(async (loadedUser: UserRead) => {
    const [mems, orgs] = await Promise.all([
      taskflowApi.getMyMemberships(),
      taskflowApi.listOrganizations(),
    ]);
    setMemberships(mems);
    setOrganizations(orgs);

    setActiveOrgId((prev) => {
      if (prev && orgs.some((o) => o.id === prev)) return prev;
      if (mems.length > 0) return mems[0].organization_id;
      if (loadedUser.is_superadmin && orgs.length > 0) return orgs[0].id;
      return null;
    });
  }, []);

  const refreshSessionData = useCallback(async () => {
    const me = await taskflowApi.getMe();
    setUser(me);
    await loadWorkspaceContext(me);
  }, [loadWorkspaceContext]);

  const setSessionFromToken = useCallback(
    async (tokenRes: TokenResponse) => {
      setAccessToken(tokenRes.access_token);
      setUser(tokenRes.user);
      await loadWorkspaceContext(tokenRes.user);
    },
    [loadWorkspaceContext],
  );

  const logout = useCallback(async () => {
    try {
      await taskflowApi.logout();
    } catch {
      // Clear client state even if session already expired
    } finally {
      setAccessToken(null);
      setUser(null);
      setMemberships([]);
      setOrganizations([]);
      setActiveOrgId(null);
      queryClient.clear();
    }
  }, [queryClient]);

  useEffect(() => {
    registerUnauthorizedHandler(() => {
      setAccessToken(null);
      setUser(null);
      setMemberships([]);
      setOrganizations([]);
      setActiveOrgId(null);
      queryClient.clear();
    });

    let cancelled = false;
    (async () => {
      try {
        const token = await refreshAccessToken();
        if (!token || cancelled) return;
        const me = await taskflowApi.getMe();
        if (cancelled) return;
        setUser(me);
        await loadWorkspaceContext(me);
      } catch {
        setAccessToken(null);
        setUser(null);
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    })();

    return () => {
      cancelled = true;
      registerUnauthorizedHandler(null);
    };
  }, [loadWorkspaceContext, queryClient]);

  const activeMembership = useMemo(
    () => memberships.find((m) => m.organization_id === activeOrgId) ?? null,
    [memberships, activeOrgId],
  );

  const activeRole = useMemo(() => {
    if (activeMembership) return activeMembership.role;
    if (user?.is_superadmin && activeOrgId) return "SUPER_ADMIN";
    return null;
  }, [activeMembership, user, activeOrgId]);

  const isGuest = Boolean(!user?.is_superadmin && activeMembership?.role === "GUEST");
  const isSuperAdmin = Boolean(user?.is_superadmin);

  const hasOrgPermission = useCallback(
    (permission: string) => {
      if (user?.is_superadmin) return true;
      if (!activeMembership) return false;
      return activeMembership.permissions.includes(permission);
    },
    [user, activeMembership],
  );

  const switchOrganization = useCallback((orgId: string) => {
    setActiveOrgId(orgId);
  }, []);

  const value: AuthContextValue = {
    user,
    isLoading,
    isAuthenticated: Boolean(user),
    memberships,
    organizations,
    activeOrgId,
    activeMembership,
    activeRole,
    isGuest,
    isSuperAdmin,
    hasOrgPermission,
    switchOrganization,
    setSessionFromToken,
    refreshSessionData,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
