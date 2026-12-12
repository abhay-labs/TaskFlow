"""Central SQLAlchemy model registry for Alembic migrations."""

from app.modules.auth.models import PasswordResetToken, User, UserSession  # noqa: F401
from app.modules.comments.models import IssueComment  # noqa: F401
from app.modules.issues.models import (  # noqa: F401
    CustomFieldDefinition,
    Issue,
    IssueComponent,
    IssueCustomFieldValue,
    IssueHistory,
    IssueLabel,
    IssueLink,
)
from app.modules.notifications.models import AuditEvent  # noqa: F401
from app.modules.organizations.models import (  # noqa: F401
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    OrganizationSettings,
)
from app.modules.projects.models import (  # noqa: F401
    Component,
    Label,
    Project,
    ProjectInvitation,
    ProjectMembership,
)
from app.modules.teams.models import Team, TeamMember  # noqa: F401
