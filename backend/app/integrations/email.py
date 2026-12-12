from dataclasses import dataclass, field
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, make_msgid
import logging
import smtplib
import ssl
from typing import Optional, Protocol
from app.core.config import get_settings

logger = logging.getLogger("taskflow.email")


@dataclass
class EmailMessage:
    to_email: str
    subject: str
    text_body: str
    html_body: str
    from_email: str
    from_name: str = "TaskFlow"
    reply_to: Optional[str] = None
    idempotency_key: Optional[str] = None


@dataclass
class EmailDeliveryResult:
    status: str  # SENT | SKIPPED_UNCONFIGURED | SKIPPED_DUPLICATE | FAILED
    message_id: Optional[str] = None
    detail: Optional[str] = None


class EmailBackend(Protocol):
    def send(self, message: EmailMessage) -> EmailDeliveryResult: ...


def classify_smtp_exception(exc: Exception) -> tuple[bool, str]:
    """Classify an SMTP/transport exception as (is_permanent, sanitized_error_code)."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return True, "smtp_auth_failed"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = [
            int(info[0])
            for info in (exc.recipients or {}).values()
            if isinstance(info, (tuple, list)) and len(info) >= 1 and isinstance(info[0], int)
        ]
        if codes and any(400 <= c < 500 for c in codes):
            return False, "smtp_recipient_4xx_temporary"
        return True, "smtp_recipient_rejected_5xx"
    if isinstance(exc, smtplib.SMTPSenderRefused):
        code = getattr(exc, "smtp_code", None)
        if isinstance(code, int) and 400 <= code < 500:
            return False, "smtp_sender_4xx_temporary"
        return True, "smtp_sender_rejected_5xx"
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return True, "smtp_not_supported"
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return False, "smtp_server_disconnected"
    if isinstance(exc, smtplib.SMTPConnectError):
        code = getattr(exc, "smtp_code", None)
        if isinstance(code, int) and 500 <= code < 600:
            return True, "smtp_connect_rejected_5xx"
        return False, "smtp_connect_error"
    if isinstance(exc, (smtplib.SMTPDataError, smtplib.SMTPHeloError, smtplib.SMTPResponseException)):
        code = getattr(exc, "smtp_code", None)
        if isinstance(code, int):
            if 500 <= code < 600:
                return True, "smtp_permanent_5xx"
            if 400 <= code < 500:
                return False, "smtp_4xx_temporary"
        return False, "smtp_response_error"
    if isinstance(exc, TimeoutError):
        return False, "smtp_timeout"
    if isinstance(exc, (ConnectionError, OSError, ssl.SSLError)):
        return False, "smtp_network_error"
    if isinstance(exc, (ValueError, UnicodeEncodeError)):
        return True, "invalid_recipient_address"
    return False, "smtp_delivery_error"


class SMTPEmailBackend:
    """Configurable SMTP backend supporting STARTTLS (e.g., smtp.gmail.com:587) and SSL."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str = "",
        password: str = "",
        use_tls: bool = True,
        use_ssl: bool = False,
        timeout: int = 15,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self.use_ssl = use_ssl
        self.timeout = timeout

    def _build_mime(self, message: EmailMessage) -> MIMEMultipart:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = message.subject
        msg["From"] = formataddr((message.from_name, message.from_email))
        msg["To"] = message.to_email
        msg["Message-ID"] = make_msgid(domain=message.from_email.split("@")[-1] if "@" in message.from_email else "taskflow.local")
        if message.reply_to:
            msg["Reply-To"] = message.reply_to
        if message.idempotency_key:
            msg["X-TaskFlow-Idempotency-Key"] = message.idempotency_key
        msg.attach(MIMEText(message.text_body, "plain", "utf-8"))
        msg.attach(MIMEText(message.html_body, "html", "utf-8"))
        return msg

    def send(self, message: EmailMessage) -> EmailDeliveryResult:
        if (
            not message.to_email
            or "@" not in message.to_email
            or "\r" in message.to_email
            or "\n" in message.to_email
        ):
            raise ValueError("Invalid recipient email address")
        if not self.host:
            return EmailDeliveryResult(
                status="SKIPPED_UNCONFIGURED",
                detail="SMTP_HOST is not configured",
            )

        # Remote hosts requiring auth (e.g., smtp.gmail.com) must not report fake delivery when credentials are empty
        is_local_sink = self.host in ("localhost", "127.0.0.1", "mailhog", "mailpit")
        if not is_local_sink and not self.password:
            return EmailDeliveryResult(
                status="SKIPPED_UNCONFIGURED",
                detail="SMTP_PASSWORD is not configured for outbound SMTP relay",
            )

        mime_msg = self._build_mime(message)
        msg_id = mime_msg["Message-ID"]

        if self.use_ssl:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=context) as server:
                if self.username and self.password:
                    server.login(self.username, self.password)
                rejected = server.send_message(mime_msg)
        else:
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as server:
                server.ehlo()
                if self.use_tls:
                    context = ssl.create_default_context()
                    server.starttls(context=context)
                    server.ehlo()
                if self.username and self.password:
                    server.login(self.username, self.password)
                rejected = server.send_message(mime_msg)

        if rejected:
            raise smtplib.SMTPRecipientsRefused(rejected)

        return EmailDeliveryResult(status="SENT", message_id=msg_id)


@dataclass
class InMemoryEmailBackend:
    """In-memory email capture backend for deterministic unit and security tests."""

    sent_messages: list[EmailMessage] = field(default_factory=list)
    fail_with: Optional[Exception] = None

    def send(self, message: EmailMessage) -> EmailDeliveryResult:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent_messages.append(message)
        return EmailDeliveryResult(
            status="SENT",
            message_id=f"<mem-{len(self.sent_messages)}@taskflow.test>",
        )


_email_backend_override: Optional[EmailBackend] = None


def set_email_backend_override(backend: Optional[EmailBackend]) -> None:
    global _email_backend_override
    _email_backend_override = backend


def get_email_backend_override() -> Optional[EmailBackend]:
    return _email_backend_override


def get_email_backend() -> EmailBackend:
    if _email_backend_override is not None:
        return _email_backend_override
    settings = get_settings()
    if settings.EMAIL_BACKEND == "memory":
        return InMemoryEmailBackend()
    if settings.EMAIL_BACKEND == "disabled":
        return _DisabledEmailBackend()
    return SMTPEmailBackend(
        host=settings.SMTP_HOST,
        port=settings.SMTP_PORT,
        username=settings.SMTP_USERNAME,
        password=settings.SMTP_PASSWORD,
        use_tls=settings.SMTP_USE_TLS,
        use_ssl=settings.SMTP_USE_SSL,
        timeout=settings.EMAIL_CONNECTION_TIMEOUT,
    )


class _DisabledEmailBackend:
    def send(self, _message: EmailMessage) -> EmailDeliveryResult:
        return EmailDeliveryResult(status="SKIPPED_UNCONFIGURED", detail="EMAIL_BACKEND=disabled")
