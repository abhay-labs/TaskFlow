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


class ProjectPermission(str, Enum):
    VIEW_PROJECT = "project:view"
    CREATE_ISSUE = "project:create_issue"
    EDIT_ISSUE = "project:edit_issue"
    MOVE_ISSUE = "project:move_issue"
    VIEW_INTERNAL_COMMENTS = "project:view_internal_comments"
    ACCESS_PRIVATE_ATTACHMENTS = "project:access_private_attachments"
    MANAGE_SPRINTS = "project:manage_sprints"
    MANAGE_BOARDS = "project:manage_boards"
    INVITE_GUESTS = "project:invite_guests"
    ADMINISTER_PROJECT = "project:administer"


# Extensible central RBAC registry (ADR-008 & ADR-009)
DEFAULT_ORG_ROLE_PERMISSIONS: dict[str, set[OrgPermission]] = {
    "GUEST": set(),  # Guests only see explicitly assigned projects; never org directory/settings/audit
    "MEMBER": {
        OrgPermission.VIEW_ORG,
        OrgPermission.VIEW_DIRECTORY,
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
    },
    "ORG_OWNER": set(OrgPermission),
}

DEFAULT_PROJECT_ROLE_PERMISSIONS: dict[str, set[ProjectPermission]] = {
    "GUEST": {
        ProjectPermission.VIEW_PROJECT,
        ProjectPermission.CREATE_ISSUE,
        ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        # Explicitly EXCLUDES VIEW_INTERNAL_COMMENTS, MANAGE_SPRINTS, MANAGE_BOARDS, ADMINISTER_PROJECT
    },
    "VIEWER": {
        ProjectPermission.VIEW_PROJECT,
        ProjectPermission.VIEW_INTERNAL_COMMENTS,
        ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
    },
    "DEVELOPER": {
        ProjectPermission.VIEW_PROJECT,
        ProjectPermission.CREATE_ISSUE,
        ProjectPermission.EDIT_ISSUE,
        ProjectPermission.MOVE_ISSUE,
        ProjectPermission.VIEW_INTERNAL_COMMENTS,
        ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
    },
    "PROJECT_LEAD": {
        ProjectPermission.VIEW_PROJECT,
        ProjectPermission.CREATE_ISSUE,
        ProjectPermission.EDIT_ISSUE,
        ProjectPermission.MOVE_ISSUE,
        ProjectPermission.VIEW_INTERNAL_COMMENTS,
        ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS,
        ProjectPermission.MANAGE_SPRINTS,
        ProjectPermission.MANAGE_BOARDS,
        ProjectPermission.INVITE_GUESTS,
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
