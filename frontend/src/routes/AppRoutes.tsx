import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { AuditLogsPage } from "@/features/administration/AuditLogsPage";
import { AdminUsersPage } from "@/features/administration/AdminUsersPage";
import { RolesPermissionsPage } from "@/features/administration/RolesPermissionsPage";
import { AutomationRulesPage } from "@/features/automation/AutomationRulesPage";
import { useAuth } from "@/features/auth/AuthContext";
import { ForgotPasswordPage } from "@/features/auth/ForgotPasswordPage";
import { LoginPage } from "@/features/auth/LoginPage";
import { RegisterPage } from "@/features/auth/RegisterPage";
import { ResetPasswordPage } from "@/features/auth/ResetPasswordPage";
import { FoundationStatusPage } from "@/features/dashboard/FoundationStatusPage";
import { AcceptInvitationPage } from "@/features/organizations/AcceptInvitationPage";
import { InvitationsPage } from "@/features/organizations/InvitationsPage";
import { MembersPage } from "@/features/organizations/MembersPage";
import { OrganizationOverviewPage } from "@/features/organizations/OrganizationOverviewPage";
import { OrganizationSettingsPage } from "@/features/organizations/OrganizationSettingsPage";
import { GuestProjectsPage } from "@/features/projects/GuestProjectsPage";
import { ProjectComponentsPage } from "@/features/projects/ProjectComponentsPage";
import { ProjectDetailPage } from "@/features/projects/ProjectDetailPage";
import { ProjectPeoplePage } from "@/features/projects/ProjectPeoplePage";
import { ProjectSettingsPage } from "@/features/projects/ProjectSettingsPage";
import { ProjectSummaryPage } from "@/features/projects/ProjectSummaryPage";
import { ProjectWorkspaceLayout } from "@/features/projects/ProjectWorkspaceLayout";
import { ProjectsPage } from "@/features/projects/ProjectsPage";
import { ProjectBoardsPage } from "@/features/boards/ProjectBoardsPage";
import { WorkflowSettingsPage } from "@/features/workflows/WorkflowSettingsPage";
import { IssueDetailPage } from "@/features/issues/IssueDetailPage";
import { MyIssuesPage } from "@/features/issues/MyIssuesPage";
import { ProjectIssuesPage } from "@/features/issues/ProjectIssuesPage";
import { NotificationPreferencesPage } from "@/features/notifications/NotificationPreferencesPage";
import { NotificationsPage } from "@/features/notifications/NotificationsPage";
import { OrgAnalyticsDashboardPage } from "@/features/reports/OrgAnalyticsDashboardPage";
import { ProjectAnalyticsDashboardPage } from "@/features/reports/ProjectAnalyticsDashboardPage";
import { ProfileSessionsPage } from "@/features/settings/ProfileSessionsPage";
import { TeamDetailPage } from "@/features/teams/TeamDetailPage";
import { TeamsPage } from "@/features/teams/TeamsPage";
import { ProtectedRoute } from "@/routes/ProtectedRoute";

function HomeRedirect() {
  const { isLoading, isAuthenticated, isGuest } = useAuth();
  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
        Loading workspace...
      </div>
    );
  }
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  return <Navigate to={isGuest ? "/guest/projects" : "/overview"} replace />;
}

export function AppRoutesSwitch() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/invitations/accept" element={<AcceptInvitationPage />} />
      <Route path="/foundation" element={<FoundationStatusPage />} />
      <Route path="/" element={<HomeRedirect />} />

      <Route element={<ProtectedRoute />}>
        <Route element={<AppShell />}>
          <Route path="/profile" element={<ProfileSessionsPage />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="/settings/notifications" element={<NotificationPreferencesPage />} />
          <Route path="/guest/projects" element={<GuestProjectsPage />} />
          <Route path="/my-issues" element={<MyIssuesPage />} />
          <Route path="/projects/:projectId" element={<ProjectWorkspaceLayout />}>
            <Route index element={<ProjectDetailPage />} />
            <Route path="summary" element={<ProjectSummaryPage />} />
            <Route path="boards" element={<ProjectBoardsPage />} />
            <Route path="boards/:boardId" element={<ProjectBoardsPage />} />
            <Route path="backlog" element={<ProjectBoardsPage initialMode="backlog" />} />
            <Route path="sprints" element={<ProjectBoardsPage initialMode="sprints" />} />
            <Route path="workflows" element={<WorkflowSettingsPage />} />
            <Route path="issues" element={<ProjectIssuesPage />} />
            <Route path="issues/:issueId" element={<IssueDetailPage />} />
            <Route path="reports" element={<ProjectAnalyticsDashboardPage />} />
            <Route path="components" element={<ProjectComponentsPage />} />
            <Route path="people" element={<ProjectPeoplePage />} />
            <Route path="automation" element={<AutomationRulesPage />} />
            <Route path="settings" element={<ProjectSettingsPage />} />
          </Route>

          <Route element={<ProtectedRoute disallowGuest />}>
            <Route path="/overview" element={<OrganizationOverviewPage />} />
            <Route path="/projects" element={<ProjectsPage />} />
            <Route path="/roles" element={<RolesPermissionsPage />} />
          </Route>

          <Route element={<ProtectedRoute disallowGuest requiredPermission="org:view_directory" />}>
            <Route path="/teams" element={<TeamsPage />} />
            <Route path="/teams/:teamId" element={<TeamDetailPage />} />
            <Route path="/members" element={<MembersPage />} />
          </Route>

          <Route element={<ProtectedRoute disallowGuest requiredPermission="org:view_reports" />}>
            <Route path="/reports" element={<OrgAnalyticsDashboardPage />} />
          </Route>

          <Route element={<ProtectedRoute disallowGuest requiredPermission="org:manage_automation" />}>
            <Route path="/automation" element={<AutomationRulesPage />} />
          </Route>

          <Route element={<ProtectedRoute disallowGuest requiredPermission="org:manage_members" />}>
            <Route path="/invitations" element={<InvitationsPage />} />
          </Route>

          <Route element={<ProtectedRoute disallowGuest requiredPermission="org:manage_settings" />}>
            <Route path="/settings" element={<OrganizationSettingsPage />} />
          </Route>

          <Route element={<ProtectedRoute disallowGuest requiredPermission="org:view_audit_logs" />}>
            <Route path="/audit-logs" element={<AuditLogsPage />} />
          </Route>

          <Route element={<ProtectedRoute requireSuperAdmin />}>
            <Route path="/admin/users" element={<AdminUsersPage />} />
          </Route>
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export function AppRoutes() {
  return (
    <BrowserRouter>
      <AppRoutesSwitch />
    </BrowserRouter>
  );
}
