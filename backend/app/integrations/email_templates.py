from datetime import datetime
import html
from typing import Literal, Optional
from urllib.parse import urlencode

InvitationKind = Literal["organization", "team", "project", "guest"]


def build_invitation_accept_url(
    *, app_base_url: str, invitation_kind: InvitationKind, raw_token: str
) -> str:
    """Build a direct, tracking-free invitation acceptance URL."""
    base = app_base_url.rstrip("/")
    route_type = "project" if invitation_kind in ("project", "guest") else "org"
    qs = urlencode({"type": route_type, "token": raw_token})
    return f"{base}/invitations/accept?{qs}"


def render_invitation_email(
    *,
    invitation_kind: InvitationKind,
    target_name: str,
    inviter_name: str,
    assigned_role: str,
    accept_url: str,
    expires_at: Optional[datetime] = None,
    team_name: Optional[str] = None,
) -> tuple[str, str, str]:
    """Render (subject, html_body, text_body) with full HTML escaping and plain-text fallback."""
    subject = "You're invited to join TaskFlow"

    kind_label_map = {
        "organization": f"{target_name} Organization",
        "team": f"{team_name or target_name} Team ({target_name})",
        "project": f"{target_name} Project",
        "guest": f"{target_name} Project (External Collaborator)",
    }
    scope_desc = kind_label_map.get(invitation_kind, target_name)
    expiry_text = (
        f"This invitation expires on {expires_at.strftime('%Y-%m-%d %H:%M UTC')}."
        if expires_at is not None
        else "This invitation expires according to the configured invitation expiry policy."
    )

    text_body = (
        "Hello,\n\n"
        f"You have been invited to join {scope_desc} on TaskFlow.\n\n"
        f"Invited by: {inviter_name}\n"
        f"Assigned role: {assigned_role}\n\n"
        "Use the secure single-use invitation link below to accept your invitation:\n\n"
        f"{accept_url}\n\n"
        f"{expiry_text}\n\n"
        "You received this email because an administrator invited your email address to collaborate on TaskFlow. "
        "If you were not expecting this invitation, you can safely ignore this email.\n\n"
        "Regards,\n"
        "TaskFlow Team\n"
    )

    e_scope = html.escape(scope_desc)
    e_inviter = html.escape(inviter_name)
    e_role = html.escape(assigned_role)
    e_expiry = html.escape(expiry_text)
    e_url = html.escape(accept_url, quote=True)

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>{html.escape(subject)}</title></head>
<body style="margin:0;padding:24px;background:#f8fafc;font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
    <tr>
      <td style="background:#0f172a;color:#ffffff;padding:18px 24px;font-size:18px;font-weight:700;">
        TaskFlow
      </td>
    </tr>
    <tr>
      <td style="padding:24px;font-size:14px;line-height:1.6;">
        <p style="margin:0 0 12px;">Hello,</p>
        <p style="margin:0 0 16px;">You have been invited to join <strong>{e_scope}</strong> on TaskFlow.</p>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="8" style="background:#f1f5f9;border-radius:6px;margin-bottom:20px;font-size:13px;">
          <tr><td><strong>Invited by:</strong> {e_inviter}</td></tr>
          <tr><td><strong>Assigned role:</strong> {e_role}</td></tr>
        </table>
        <p style="margin:0 0 20px;">
          <a href="{e_url}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 18px;border-radius:6px;">
            Accept Invitation
          </a>
        </p>
        <p style="margin:0 0 12px;font-size:12px;color:#475569;">
          Or copy and open this secure link in your browser:<br />
          <span style="word-break:break-all;color:#1e293b;">{e_url}</span>
        </p>
        <p style="margin:0 0 12px;font-size:12px;color:#475569;">{e_expiry}</p>
        <hr style="border:none;border-top:1px solid #e2e8f0;margin:18px 0;" />
        <p style="margin:0;font-size:12px;color:#64748b;">
          You received this email because an authorized administrator invited your email address to TaskFlow.
          If you were not expecting this invitation, you can safely ignore this message.
        </p>
        <p style="margin:12px 0 0;font-size:13px;font-weight:600;">Regards,<br />TaskFlow Team</p>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, html_body, text_body


def build_notification_issue_url(
    *, app_base_url: str, project_id: str, issue_id: str
) -> str:
    """Build a direct URL to the related TaskFlow issue."""
    base = app_base_url.rstrip("/")
    return f"{base}/projects/{project_id}/issues/{issue_id}"


def build_notification_settings_url(*, app_base_url: str) -> str:
    """Build a direct URL to user notification preferences."""
    return f"{app_base_url.rstrip('/')}/settings/notifications"


def render_notification_email(
    *,
    event_type: str,
    recipient_name: str,
    actor_name: str,
    project_name: str,
    issue_key: str,
    issue_summary: str,
    issue_url: str,
    settings_url: str,
    visibility: str = "EXTERNAL",
    context: Optional[dict] = None,
) -> tuple[str, str, str]:
    """Render HTML and plain-text email copy for notification events without exposing raw internal comments."""
    ctx = context or {}
    safe_proj = project_name.strip() or "TaskFlow Project"
    safe_actor = actor_name.strip() or "A team member"
    safe_rcpt = recipient_name.strip() or "there"
    safe_summary = (issue_summary.strip() or "View issue details in TaskFlow")[:120]

    detail_rows: list[tuple[str, str]] = [
        ("Project", safe_proj),
        ("Issue", f"{issue_key}: {safe_summary}"),
        ("Actor", safe_actor),
    ]

    if event_type == "ISSUE_ASSIGNED":
        subject = f"[TaskFlow] {issue_key} assigned to you"
        headline = f"{safe_actor} assigned {issue_key} to you."
    elif event_type == "ISSUE_MENTIONED":
        subject = f"[TaskFlow] You were mentioned on {issue_key}"
        headline = f"{safe_actor} mentioned you in {issue_key}."
    elif event_type == "COMMENT_MENTIONED":
        subject = f"[TaskFlow] Mentioned in a comment on {issue_key}"
        headline = f"{safe_actor} mentioned you in a discussion on {issue_key}."
    elif event_type == "COMMENT_REPLIED":
        subject = f"[TaskFlow] New reply on {issue_key}"
        headline = f"{safe_actor} replied to a thread on {issue_key}."
    elif event_type == "COMMENT_CREATED":
        subject = f"[TaskFlow] New comment on {issue_key}"
        headline = f"{safe_actor} added a comment on {issue_key}."
    elif event_type == "ISSUE_STATUS_CHANGED":
        old_s = str(ctx.get("old_status") or "Previous")
        new_s = str(ctx.get("new_status") or "Updated")
        subject = f"[TaskFlow] {issue_key} moved to {new_s}"
        headline = f"{safe_actor} updated {issue_key} workflow status."
        detail_rows.append(("Status", f"{old_s} -> {new_s}"))
    elif event_type == "ISSUE_PRIORITY_CHANGED":
        old_p = str(ctx.get("old_priority") or "Previous")
        new_p = str(ctx.get("new_priority") or "Updated")
        subject = f"[TaskFlow] {issue_key} priority changed to {new_p}"
        headline = f"{safe_actor} updated {issue_key} priority."
        detail_rows.append(("Priority", f"{old_p} -> {new_p}"))
    elif event_type == "ISSUE_DUE_DATE_CHANGED":
        new_d = str(ctx.get("new_due_date") or "Cleared")
        subject = f"[TaskFlow] {issue_key} due date updated"
        headline = f"{safe_actor} updated the due date on {issue_key}."
        detail_rows.append(("Due Date", new_d))
    elif event_type == "AUTOMATION_ALERT":
        rule_name = str(ctx.get("rule_name") or "Automation Rule")[:80]
        msg = str(ctx.get("message") or f"Automation rule executed on {issue_key}.")[:240]
        subject = f"[TaskFlow] Automation alert for {issue_key}"
        headline = f"Automation '{html.escape(rule_name)}': {html.escape(msg)}"
    else:
        subject = f"[TaskFlow] Update on {issue_key}"
        headline = f"{safe_actor} updated {issue_key}."

    if visibility == "INTERNAL":
        detail_rows.append(("Visibility", "Internal team discussion (open TaskFlow to view)"))

    text_details = "\n".join(f"- {k}: {v}" for k, v in detail_rows)
    text_body = (
        f"Hello {safe_rcpt},\n\n"
        f"{headline}\n\n"
        f"{text_details}\n\n"
        f"Open issue in TaskFlow:\n{issue_url}\n\n"
        f"Manage notification preferences:\n{settings_url}\n\n"
        "You received this notification based on your TaskFlow workspace role and preferences.\n"
        "— TaskFlow\n"
    )

    e_subject = html.escape(subject)
    e_rcpt = html.escape(safe_rcpt)
    e_headline = html.escape(headline)
    e_url = html.escape(issue_url, quote=True)
    e_settings = html.escape(settings_url, quote=True)
    html_detail_rows = "".join(
        f'<tr><td style="padding:4px 0;color:#475569;width:110px;"><strong>{html.escape(k)}:</strong></td>'
        f'<td style="padding:4px 0;color:#0f172a;">{html.escape(v)}</td></tr>'
        for k, v in detail_rows
    )

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>{e_subject}</title></head>
<body style="margin:0;padding:24px;background:#f8fafc;font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:580px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
    <tr>
      <td style="background:#0f172a;color:#ffffff;padding:16px 24px;font-size:17px;font-weight:700;letter-spacing:-0.01em;">
        TaskFlow Notification
      </td>
    </tr>
    <tr>
      <td style="padding:24px;font-size:14px;line-height:1.6;">
        <p style="margin:0 0 10px;">Hello {e_rcpt},</p>
        <p style="margin:0 0 16px;font-weight:600;color:#0f172a;">{e_headline}</p>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f1f5f9;border-radius:8px;padding:12px 14px;margin-bottom:20px;font-size:13px;">
          {html_detail_rows}
        </table>
        <p style="margin:0 0 20px;">
          <a href="{e_url}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 18px;border-radius:6px;">
            View Issue in TaskFlow
          </a>
        </p>
        <hr style="border:none;border-top:1px solid #e2e8f0;margin:18px 0;" />
        <p style="margin:0;font-size:12px;color:#64748b;">
          You received this email because of your notification preferences in TaskFlow.
          <a href="{e_settings}" style="color:#2563eb;text-decoration:underline;">Manage notification settings</a>.
        </p>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, html_body, text_body
