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
