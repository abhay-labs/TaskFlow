from enum import Enum, IntEnum


class OrgRoleLevel(IntEnum):
    GUEST = 5
    MEMBER = 10
    ORG_ADMIN = 20
    ORG_OWNER = 30


class ProjectRoleLevel(IntEnum):
    VIEWER = 10
    DEVELOPER = 20
    PROJECT_LEAD = 30
    PROJECT_ADMIN = 40


class OrgPermission(str, Enum):
    VIEW_ORG = "org:view"
    MANAGE_MEMBERS = "org:manage_members"
    MANAGE_TEAMS = "org:manage_teams"
    CREATE_PROJECT = "org:create_project"
    VIEW_AUDIT_LOGS = "org:view_audit_logs"
    MANAGE_CUSTOM_FIELDS = "org:manage_custom_fields"


class ProjectPermission(str, Enum):
    VIEW_PROJECT = "project:view"
    CREATE_ISSUE = "project:create_issue"
    EDIT_ISSUE = "project:edit_issue"
    MOVE_ISSUE = "project:move_issue"
    MANAGE_SPRINTS = "project:manage_sprints"
    MANAGE_BOARDS = "project:manage_boards"
    ADMINISTER_PROJECT = "project:administer"


# Extensible default policy registry (ADR-008: only ORG_ADMIN & ORG_OWNER can create projects initially)
DEFAULT_ORG_ROLE_PERMISSIONS: dict[str, set[OrgPermission]] = {
    "GUEST": {OrgPermission.VIEW_ORG},
    "MEMBER": {OrgPermission.VIEW_ORG},
    "ORG_ADMIN": {
        OrgPermission.VIEW_ORG,
        OrgPermission.MANAGE_MEMBERS,
        OrgPermission.MANAGE_TEAMS,
        OrgPermission.CREATE_PROJECT,
        OrgPermission.VIEW_AUDIT_LOGS,
        OrgPermission.MANAGE_CUSTOM_FIELDS,
    },
    "ORG_OWNER": set(OrgPermission),
}


def org_role_has_permission(role: str, permission: OrgPermission) -> bool:
    return permission in DEFAULT_ORG_ROLE_PERMISSIONS.get(role, set())
