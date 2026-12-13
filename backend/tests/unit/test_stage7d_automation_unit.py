import uuid
import pytest
from pydantic import ValidationError
from app.core.config import Settings
from app.core.permissions import (
    OrgPermission,
    ProjectPermission,
    org_role_has_permission,
    project_role_has_permission,
)
from app.modules.automation.dsl import evaluate_condition_ast, render_safe_template
from app.modules.automation.schemas import AutomationRuleCreateRequest


def test_stage7d_automation_permissions_and_config():
    assert org_role_has_permission("ORG_OWNER", OrgPermission.MANAGE_AUTOMATION) is True
    assert org_role_has_permission("ORG_ADMIN", OrgPermission.MANAGE_AUTOMATION) is True
    assert org_role_has_permission("MEMBER", OrgPermission.MANAGE_AUTOMATION) is False
    assert org_role_has_permission("GUEST", OrgPermission.MANAGE_AUTOMATION) is False

    assert project_role_has_permission("PROJECT_ADMIN", ProjectPermission.MANAGE_AUTOMATION) is True
    assert project_role_has_permission("PROJECT_LEAD", ProjectPermission.MANAGE_AUTOMATION) is False
    assert project_role_has_permission("DEVELOPER", ProjectPermission.MANAGE_AUTOMATION) is False
    assert project_role_has_permission("VIEWER", ProjectPermission.MANAGE_AUTOMATION) is False
    assert project_role_has_permission("GUEST", ProjectPermission.MANAGE_AUTOMATION) is False

    with pytest.raises(ValidationError):
        Settings(AUTOMATION_PROCESSING_LEASE_SECONDS=45)

    with pytest.raises(ValidationError):
        Settings(AUTOMATION_MAX_DEPTH=0)

    s = Settings()
    assert s.AUTOMATION_MAX_DEPTH == 3
    assert s.AUTOMATION_PROCESSING_LEASE_SECONDS == 120


def test_condition_ast_bounds_and_evaluation():
    # Valid rule passes schema validation
    req = AutomationRuleCreateRequest(
        name="Escalate high bugs",
        trigger_event="ISSUE_CREATED",
        condition={
            "op": "AND",
            "rules": [
                {"field": "issue_type", "op": "eq", "value": "BUG"},
                {
                    "op": "OR",
                    "rules": [
                        {"field": "priority", "op": "in", "value": ["HIGH", "HIGHEST"]},
                        {"field": "labels", "op": "contains", "value": "urgent"},
                    ],
                },
            ],
        },
        actions=[{"type": "UPDATE_FIELDS", "priority": "HIGHEST"}],
    )
    assert req.trigger_event == "ISSUE_CREATED"

    # Depth 4 (> MAX_CONDITION_AST_DEPTH = 3) must fail validation
    with pytest.raises(ValidationError):
        AutomationRuleCreateRequest(
            name="Too deep",
            trigger_event="ISSUE_CREATED",
            condition={
                "op": "AND",
                "rules": [
                    {
                        "op": "OR",
                        "rules": [
                            {
                                "op": "AND",
                                "rules": [
                                    {
                                        "op": "OR",
                                        "rules": [{"field": "priority", "op": "eq", "value": "HIGH"}],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            },
            actions=[{"type": "UPDATE_FIELDS", "priority": "HIGHEST"}],
        )

    # > 20 predicates rejected
    with pytest.raises(ValidationError):
        AutomationRuleCreateRequest(
            name="Too many predicates",
            trigger_event="ISSUE_CREATED",
            condition={
                "op": "AND",
                "rules": [{"field": "priority", "op": "eq", "value": "HIGH"} for _ in range(21)],
            },
            actions=[{"type": "UPDATE_FIELDS", "priority": "HIGHEST"}],
        )

    # Disallowed field / extra keys rejected
    with pytest.raises(ValidationError):
        AutomationRuleCreateRequest(
            name="Bad field",
            trigger_event="ISSUE_CREATED",
            condition={"op": "AND", "rules": [{"field": "__class__", "op": "eq", "value": "x"}]},
            actions=[{"type": "UPDATE_FIELDS", "priority": "HIGHEST"}],
        )

    ctx = {
        "issue_type": "BUG",
        "priority": "MEDIUM",
        "labels": ["Urgent", "Customer"],
        "story_points": 8,
        "new_status_key": "IN_PROGRESS",
        "old_status_key": "OPEN",
    }
    assert evaluate_condition_ast(req.condition.model_dump(mode="json"), ctx) is True
    assert (
        evaluate_condition_ast(
            {"op": "AND", "rules": [{"field": "status_key", "op": "changed_to", "value": "IN_PROGRESS"}]},
            ctx,
        )
        is True
    )
    assert (
        evaluate_condition_ast(
            {"op": "AND", "rules": [{"field": "story_points", "op": "gte", "value": 5}]},
            ctx,
        )
        is True
    )


def test_safe_template_expansion_no_eval():
    rendered = render_safe_template(
        "Issue {{issue.key}} ({{issue.priority}}): {{issue.summary}} {{__import__('os')}}",
        {"key": "CORE-42", "priority": "HIGH", "summary": "Fix crash", "status": "OPEN"},
    )
    assert rendered == "Issue CORE-42 (HIGH): Fix crash {{__import__('os')}}"
