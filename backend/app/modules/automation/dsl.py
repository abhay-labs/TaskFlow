from datetime import date, datetime
import re
from typing import Any, Optional
from app.modules.automation.schemas import (
    ConditionGroup,
    ConditionPredicate,
    count_condition_ast,
)

_SAFE_TEMPLATE_RE = re.compile(r"\{\{\s*(issue\.(?:key|summary|priority|status|issue_type))\s*\}\}")


def evaluate_condition_ast(
    condition_json: dict[str, Any],
    context: dict[str, Any],
) -> bool:
    """Safely evaluate a validated declarative AST against an immutable event+issue context."""
    group = ConditionGroup.model_validate(condition_json or {})
    count_condition_ast(group)
    return _eval_group(group, context)


def _eval_group(group: ConditionGroup, context: dict[str, Any]) -> bool:
    if not group.rules:
        return True
    if group.op == "OR":
        return any(
            _eval_predicate(node, context)
            if isinstance(node, ConditionPredicate)
            else _eval_group(node, context)
            for node in group.rules
        )
    return all(
        _eval_predicate(node, context)
        if isinstance(node, ConditionPredicate)
        else _eval_group(node, context)
        for node in group.rules
    )


def _norm_scalar(val: Any) -> Any:
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if val is None:
        return None
    return str(val)


def _eval_predicate(pred: ConditionPredicate, context: dict[str, Any]) -> bool:
    actual = context.get(pred.field)
    op = pred.op

    if op == "is_empty":
        return actual is None or actual == "" or (isinstance(actual, (list, set)) and len(actual) == 0)
    if op == "is_not_empty":
        return not (
            actual is None or actual == "" or (isinstance(actual, (list, set)) and len(actual) == 0)
        )

    if op == "changed_to":
        changed_map = context.get("_changed") or {}
        if pred.field in changed_map:
            new_v = changed_map[pred.field].get("new")
            return _norm_scalar(new_v) == _norm_scalar(pred.value)
        if pred.field == "status_key" and "new_status_key" in context:
            return _norm_scalar(context.get("new_status_key")) == _norm_scalar(pred.value)
        if pred.field == "priority" and "new_priority" in context:
            return _norm_scalar(context.get("new_priority")) == _norm_scalar(pred.value)
        return False

    if op == "changed_from":
        changed_map = context.get("_changed") or {}
        if pred.field in changed_map:
            old_v = changed_map[pred.field].get("old")
            return _norm_scalar(old_v) == _norm_scalar(pred.value)
        if pred.field == "status_key" and "old_status_key" in context:
            return _norm_scalar(context.get("old_status_key")) == _norm_scalar(pred.value)
        if pred.field == "priority" and "old_priority" in context:
            return _norm_scalar(context.get("old_priority")) == _norm_scalar(pred.value)
        return False

    if op == "eq":
        if isinstance(actual, (int, float)) and isinstance(pred.value, (int, float)):
            return float(actual) == float(pred.value)
        return _norm_scalar(actual) == _norm_scalar(pred.value)

    if op == "neq":
        if isinstance(actual, (int, float)) and isinstance(pred.value, (int, float)):
            return float(actual) != float(pred.value)
        return _norm_scalar(actual) != _norm_scalar(pred.value)

    if op in {"in", "not_in"}:
        candidates = {_norm_scalar(v) for v in (pred.value if isinstance(pred.value, list) else [])}
        if isinstance(actual, (list, set, tuple)):
            matched = any(_norm_scalar(item) in candidates for item in actual)
        else:
            matched = _norm_scalar(actual) in candidates
        return matched if op == "in" else not matched

    if op == "contains":
        target = _norm_scalar(pred.value)
        if target is None:
            return False
        if isinstance(actual, (list, set, tuple)):
            return any(target.lower() == str(item).lower() for item in actual)
        if actual is None:
            return False
        return target.lower() in str(actual).lower()

    # Numeric or ISO-date comparisons
    if op in {"gt", "gte", "lt", "lte"}:
        if actual is None or pred.value is None:
            return False
        try:
            a_num = float(actual) if not isinstance(actual, (date, datetime)) else None
            b_num = float(pred.value) if a_num is not None and not isinstance(pred.value, list) else None
            if a_num is not None and b_num is not None:
                left, right = a_num, b_num
            else:
                left = _norm_scalar(actual)
                right = _norm_scalar(pred.value)
        except (TypeError, ValueError):
            left = _norm_scalar(actual)
            right = _norm_scalar(pred.value)
        if left is None or right is None:
            return False
        if op == "gt":
            return left > right
        if op == "gte":
            return left >= right
        if op == "lt":
            return left < right
        return left <= right

    return False


def render_safe_template(template: str, issue_ctx: dict[str, Optional[str]]) -> str:
    """Safely expand only strictly allowlisted `{{issue.*}}` placeholders with zero expression eval."""
    mapping = {
        "issue.key": str(issue_ctx.get("key") or ""),
        "issue.summary": str(issue_ctx.get("summary") or ""),
        "issue.priority": str(issue_ctx.get("priority") or ""),
        "issue.status": str(issue_ctx.get("status") or ""),
        "issue.issue_type": str(issue_ctx.get("issue_type") or ""),
    }

    def _replace(match: re.Match[str]) -> str:
        return mapping.get(match.group(1), "")

    return _SAFE_TEMPLATE_RE.sub(_replace, template)
