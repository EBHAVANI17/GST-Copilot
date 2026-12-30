"""Send email: invites, password resets, reminders (M7.1).

Backends (EMAIL_BACKEND): "none" sends nothing, "console" logs the message (local dev),
"smtp" sends via SMTP_HOST, "memory" appends to OUTBOX (tests). Sending never raises
into a request: a failure is logged and reported as False.
"""

import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

from gst_copilot.config import get_settings

log = logging.getLogger("gst_copilot.mail")


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    body: str


OUTBOX: list[Mail] = []  # "memory" backend


def email_enabled() -> bool:
    return get_settings().email_backend != "none"


def _smtp_send(msg: EmailMessage) -> None:
    s = get_settings()
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
        if s.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if s.smtp_username:
            smtp.login(s.smtp_username, s.smtp_password)
        smtp.send_message(msg)


async def send_email_checked(to: str, subject: str, body: str) -> str | None:
    """Like send_email, but returns why it failed (None when sent), for the admin's
    "send a test email" check. The reason names the step, never the password."""
    s = get_settings()
    if s.email_backend == "none":
        return "Email is off: set EMAIL_BACKEND=smtp and the SMTP settings on the server."
    if s.email_backend != "smtp":
        return None if await send_email(to, subject, body) else "Sending failed."
    if not s.smtp_host:
        return "SMTP_HOST is not set."
    msg = EmailMessage()
    msg["From"] = s.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        await asyncio.to_thread(_smtp_send, msg)
    except smtplib.SMTPAuthenticationError:
        return "The SMTP server refused the username or password (SMTP_USERNAME, SMTP_PASSWORD)."
    except smtplib.SMTPSenderRefused:
        return (
            f"The SMTP server refused the sender {s.email_from!r}: use a sender address "
            "it has verified (EMAIL_FROM)."
        )
    except smtplib.SMTPRecipientsRefused:
        return f"The SMTP server refused the recipient {to}."
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("test email failed", extra={"fields": {"error": type(exc).__name__}})
        return (
            f"Could not reach or talk to {s.smtp_host}:{s.smtp_port} ({type(exc).__name__}). "
            "Check SMTP_HOST, SMTP_PORT and SMTP_STARTTLS."
        )
    return None


async def _deliver(to: str, subject: str, body: str) -> str | None:
    """Send one email through the configured backend: None when sent, else why not."""
    s = get_settings()
    if s.email_backend == "none":
        return "Email is off (EMAIL_BACKEND=none)."
    if s.email_backend == "memory":
        OUTBOX.append(Mail(to, subject, body))
        return None
    if s.email_backend == "console":
        log.info(
            "email (console backend)",
            extra={"fields": {"to": to, "subject": subject, "body": body}},
        )
        return None
    msg = EmailMessage()
    msg["From"] = s.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        await asyncio.to_thread(_smtp_send, msg)
    except Exception as exc:
        log.exception("email failed", extra={"fields": {"subject": subject}})
        return f"{type(exc).__name__}: {exc}"
    return None


async def deliver(to: str, subject: str, body: str) -> str | None:
    """Indirection so tests can make delivery fail."""
    return await _deliver(to, subject, body)


async def send_email(
    to: str, subject: str, body: str, *, kind: str = "other", org_id: int | None = None
) -> bool:
    """Send and record in the email outbox (ADR 0053): a failure is retried later."""
    if get_settings().email_backend == "none":
        return False
    from gst_copilot.ops.outbox import record_and_send

    return await record_and_send(deliver_now, to, subject, body, kind, org_id)


async def deliver_now(to: str, subject: str, body: str) -> str | None:
    return await deliver(to, subject, body)


def link(path: str) -> str:
    return f"{get_settings().app_base_url.rstrip('/')}{path}"


def invite_body(name: str, firm: str, inviter: str, url: str, hours: int) -> str:
    return (
        f"Hello {name},\n\n"
        f"{inviter} added you to {firm} on GST Copilot.\n\n"
        f"Set your password and sign in here (the link works for {hours} hours, once):\n"
        f"{url}\n\n"
        "If you did not expect this email, you can ignore it.\n"
    )


def reset_body(name: str, url: str, minutes: int) -> str:
    return (
        f"Hello {name},\n\n"
        "Someone asked to reset your GST Copilot password. If it was you, choose a new "
        f"password here (the link works for {minutes} minutes, once):\n{url}\n\n"
        "If it was not you, ignore this email: your password stays the same.\n"
    )
