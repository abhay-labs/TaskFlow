from enum import Enum, IntEnum


class OrgRoleLevel(IntEnum):
    GUEST = 5
    MEMBER = 10
    ORG_ADMIN = 20
    ORG_OWNER = 30


class ProjectRoleLevel(IntEnum):
    GUEST = 5
    VIEWER = 10
    DEVELOPER = 20
    PROJECT_LEAD = 30
    PROJECT_ADMIN = 40


ORG_ROLE_LEVEL_MAP: dict[str, OrgRoleLevel] = {
    "GUEST": OrgRoleLevel.GUEST,
    "MEMBER": OrgRoleLevel.MEMBER,
    "ORG_ADMIN": OrgRoleLevel.ORG_ADMIN,
    "ORG_OWNER": OrgRoleLevel.ORG_OWNER,
}

PROJECT_ROLE_LEVEL_MAP: dict[str, ProjectRoleLevel] = {
    "GUEST": ProjectRoleLevel.GUEST,
    "VIEWER": ProjectRoleLevel.VIEWER,
    "DEVELOPER": ProjectRoleLevel.DEVELOPER,
    "PROJECT_LEAD": ProjectRoleLevel.PROJECT_LEAD,
    "PROJECT_ADMIN": ProjectRoleLevel.PROJECT_ADMIN,
}


class OrgPermission(str, Enum):
    VIEW_ORG = "org:view"
    VIEW_DIRECTORY = "org:view_directory"
    MANAGE_ORG_SETTINGS = "org:manage_settings"
    MANAGE_MEMBERS = "org:manage_members"
    INVITE_GUESTS = "org:invite_guests"
    MANAGE_TEAMS = "org:manage_teams"
    CREATE_PROJECT = "org:create_project"
    VIEW_AUDIT_LOGS = "org:view_audit_logs"
    MANAGE_CUSTOM_FIELDS = "org:manage_custom_fields"
    TRANSFER_OWNERSHIP = "org:transfer_ownership"
    VIEW_ORG_REPORTS = "org:view_reports"
    EXPORT_ORG_REPORTS = "org:export_reports"
    MANAGE_AUTOMATION = "org:manage_automation"


class ProjectPermission(str, Enum):
    VIEW_PROJECT = "project:view"
    CREATE_ISSUE = "project:create_issue"
    EDIT_ISSUE = "project:edit_issue"
    MOVE_ISSUE = "project:move_issue"
    ASSIGN_ISSUE = "project:assign_issue"
    ARCHIVE_ISSUE = "project:archive_issue"
    ADD_COMMENT = "project:add_comment"
    MODERATE_COMMENTS = "project:moderate_comments"
    VIEW_INTERNAL_COMMENTS = "project:view_internal_comments"
    ACCESS_PRIVATE_ATTACHMENTS = "project:access_private_attachments"
    UPLOAD_ATTACHMENT = "project:upload_attachment"
    DELETE_ATTACHMENT = "project:delete_attachment"
    MANAGE_LABELS = "project:manage_labels"
    MANAGE_COMPONENTS = "project:manage_components"
    MANAGE_CUSTOM_FIELDS = "project:manage_custom_fields"
    EDIT_PROJECT_SETTINGS = "project:edit_settings"
    MANAGE_MEMBERS = "project:manage_members"
    ARCHIVE_PROJECT = "project:archive"
    MANAGE_WORKFLOWS = "project:manage_workflows"
    MANAGE_SPRINTS = "project:manage_sprints"
    MANAGE_BOARDS = "project:manage_boards"
    INVITE_GUESTS = "project:invite_guests"
    ADMINISTER_PROJECT = "project:administer"
    VIEW_REPORTS = "project:view_reports"
    EXPORT_REPORTS = "project:export_reports"
    MANAGE_AUTOMATION = "project:manage_automation"


# Extensible central RBAC registry (ADR-008 & ADR-009)
DEFAULT_ORG_ROLE_PERMISSIONS: dict[str, set[OrgPermission]] = {
    "GUEST": set(),  # Guests only see explicitly assigned projects; never org directory/settings/audit
    "MEMBER": {
        OrgPermission.VIEW_ORG,
        OrgPermission.VIEW_DIRECTORY,
        OrgPermission.VIEW_ORG_REPORTS,
        OrgPermission.EXPORT_ORG_REPORTS,
    },
    "ORG_ADMIN": {
        OrgPermission.VIEW_ORG,
        OrgPermission.VIEW_DIRECTORY,
        OrgPermission.MANAGE_ORG_SETTINGS,
        OrgPermission.MANAGE_MEMBERS,
        OrgPermission.INVITE_GUESTS,
        OrgPermission.MANAGE_TEAMS,
        OrgPermission.CREATE_PROJECT,
        OrgPermission.VIEW_AUDIT_LOGS,
        OrgPermission.MANAGE_CUSTOM_FIELDS,
        OrgPermission.VIEW_ORG_REPORTS,
        OrgPermission.EXPORT_ORG_REPORTS,
        OrgPermission.MANAGE_AUTOMATION,
    },
    "ORG_OWNER": set(OrgPermission),
}

DEFAULT_PROJECT_ROLE_PERMISSIONS: dict[str, set[ProjectPermission]] = {
    "GUEST": {
        ProjectPermission.VIEW_PROJECT,
        ProjectPermission.CREATE_ISSUE,
        ProjectPermission.ADD_COMMENT,  # Restricted strictly to EXTERNAL visibility on server
        ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        ProjectPermission.UPLOAD_ATTACHMENT,  # Permitted only on assigned non-archived projects
        ProjectPermission.VIEW_REPORTS,  # Strictly external non-sensitive project summaries only
        # Explicitly EXCLUDES EDIT_ISSUE, ASSIGN_ISSUE, ARCHIVE_ISSUE, VIEW_INTERNAL_COMMENTS, DELETE_ATTACHMENT,
        # EXPORT_REPORTS, MANAGE_LABELS, MANAGE_COMPONENTS, MANAGE_CUSTOM_FIELDS, EDIT_PROJECT_SETTINGS,
        # MANAGE_MEMBERS, ADMINISTER_PROJECT
    },
    "VIEWER": {
        ProjectPermission.VIEW_PROJECT,
        ProjectPermission.VIEW_INTERNAL_COMMENTS,
        ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        ProjectPermission.VIEW_REPORTS,
        ProjectPermission.EXPORT_REPORTS,
        # Read-only role: cannot create, edit, assign, archive, comment, upload, delete attachments, or administer
    },
    "DEVELOPER": {
        ProjectPermission.VIEW_PROJECT,
        ProjectPermission.CREATE_ISSUE,
        ProjectPermission.EDIT_ISSUE,
        ProjectPermission.MOVE_ISSUE,
        ProjectPermission.ASSIGN_ISSUE,
        ProjectPermission.ADD_COMMENT,
        ProjectPermission.VIEW_INTERNAL_COMMENTS,
        ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        ProjectPermission.UPLOAD_ATTACHMENT,
        ProjectPermission.DELETE_ATTACHMENT,  # Own attachments unless Lead/Admin
        ProjectPermission.VIEW_REPORTS,
        ProjectPermission.EXPORT_REPORTS,
    },
    "PROJECT_LEAD": {
        ProjectPermission.VIEW_PROJECT,
        ProjectPermission.CREATE_ISSUE,
        ProjectPermission.EDIT_ISSUE,
        ProjectPermission.MOVE_ISSUE,
        ProjectPermission.ASSIGN_ISSUE,
        ProjectPermission.ARCHIVE_ISSUE,  # Limited on server: cannot archive EPICs with children
        ProjectPermission.ADD_COMMENT,
        ProjectPermission.MODERATE_COMMENTS,
        ProjectPermission.VIEW_INTERNAL_COMMENTS,
        ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        ProjectPermission.UPLOAD_ATTACHMENT,
        ProjectPermission.DELETE_ATTACHMENT,
        ProjectPermission.MANAGE_LABELS,
        ProjectPermission.MANAGE_COMPONENTS,
        ProjectPermission.MANAGE_CUSTOM_FIELDS,
        ProjectPermission.EDIT_PROJECT_SETTINGS,  # Limited: cannot change project key or archive project
        ProjectPermission.MANAGE_MEMBERS,  # Limited: cannot grant/revoke PROJECT_ADMIN
        ProjectPermission.MANAGE_SPRINTS,
        ProjectPermission.MANAGE_BOARDS,
        ProjectPermission.INVITE_GUESTS,
        ProjectPermission.VIEW_REPORTS,
        ProjectPermission.EXPORT_REPORTS,
    },
    "PROJECT_ADMIN": set(ProjectPermission),
}


def org_role_has_permission(role: str, permission: OrgPermission) -> bool:
    return permission in DEFAULT_ORG_ROLE_PERMISSIONS.get(role, set())


def project_role_has_permission(role: str, permission: ProjectPermission) -> bool:
    return permission in DEFAULT_PROJECT_ROLE_PERMISSIONS.get(role, set())


def get_org_permissions_for_role(role: str) -> list[str]:
    return sorted(p.value for p in DEFAULT_ORG_ROLE_PERMISSIONS.get(role, set()))


def get_project_permissions_for_role(role: str) -> list[str]:
    return sorted(p.value for p in DEFAULT_PROJECT_ROLE_PERMISSIONS.get(role, set()))
