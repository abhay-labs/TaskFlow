"""Central SQLAlchemy model registry for Alembic migrations."""

from app.modules.attachments.models import Attachment  # noqa: F401
from app.modules.auth.models import PasswordResetToken, User, UserSession  # noqa: F401
from app.modules.automation.models import (  # noqa: F401
    AutomationExecution,
    AutomationOutbox,
    AutomationRule,
)
from app.modules.boards.models import Board, BoardColumn, BoardMembership  # noqa: F401
from app.modules.comments.models import CommentMention, IssueComment  # noqa: F401
from app.modules.issues.models import (  # noqa: F401
    CustomFieldDefinition,
    Issue,
    IssueComponent,
    IssueCustomFieldValue,
    IssueHistory,
    IssueLabel,
    IssueLink,
)
from app.modules.notifications.models import (  # noqa: F401
    AuditEvent,
    EmailDeliveryLog,
    Notification,
    NotificationOutbox,
    NotificationPreference,
)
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
from app.modules.sprints.models import Sprint, SprintIssue  # noqa: F401
from app.modules.teams.models import Team, TeamMember  # noqa: F401
from app.modules.workflows.models import Workflow, WorkflowStatus, WorkflowTransition  # noqa: F401
