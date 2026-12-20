"""Deliver single-use account recovery links and replace credentials."""

import logging
import smtplib
import ssl
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import new_session_token, password_hash, session_digest
from app.modules.audit.service import record_change
from app.modules.identity.models import Account, PasswordReset
from app.modules.identity.service import as_utc, revoke_account_sessions

logger = logging.getLogger(__name__)
LINK_LIFETIME = timedelta(minutes=30)
RESEND_DELAY = timedelta(minutes=1)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}


def delivery_enabled(settings: Settings) -> bool:
    url = settings.public_app_url
    if not (url and settings.smtp_host and settings.smtp_sender):
        return False
    if url.username or url.password or url.query or url.fragment or url.path not in (None, "", "/"):
        return False
    local = settings.app_env == "development" and url.host in LOCAL_HOSTS
    if url.scheme != "https" and not local:
        return False
    if settings.smtp_security == "local":
        return local and settings.smtp_host in LOCAL_HOSTS and not settings.smtp_user and not settings.smtp_password
    return bool(settings.smtp_user) == bool(settings.smtp_password)


def request_reset(db: Session, email: str) -> tuple[str, str] | None:
    account = db.scalar(select(Account).where(Account.email == email.casefold(), Account.active).with_for_update())
    if account is None:
        return None
    now = datetime.now(UTC)
    previous = db.get(PasswordReset, account.id)
    if previous and as_utc(previous.requested_at) + RESEND_DELAY > now:
        return None
    token = new_session_token()
    reset = previous or PasswordReset(account_id=account.id)
    reset.token_digest = session_digest(token)
    reset.requested_at = now
    reset.expires_at = now + LINK_LIFETIME
    db.add(reset)
    address = account.email
    db.commit()
    return address, token


def send_reset_link(settings: Settings, address: str, token: str) -> None:
    if not delivery_enabled(settings):
        return
    url = str(settings.public_app_url).rstrip("/") + "/reset-password#token=" + token
    message = EmailMessage()
    message["From"] = settings.smtp_sender
    message["To"] = address
    message["Subject"] = "Reset your FirstGear password"
    message.set_content(
        "Choose a new FirstGear password using this link:\n\n"
        f"{url}\n\nThe link expires in 30 minutes. If you didn't request it, you can ignore this email."
    )
    context = ssl.create_default_context()
    try:
        connection = (smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10, context=context)
                      if settings.smtp_security == "tls"
                      else smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10))
        with connection as smtp:
            if settings.smtp_security == "starttls":
                smtp.starttls(context=context)
            if settings.smtp_user and settings.smtp_password:
                smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.warning("Password reset email delivery failed")


def complete_reset(db: Session, token: str, password: str) -> None:
    digest = session_digest(token)
    account_id = db.scalar(select(PasswordReset.account_id).where(PasswordReset.token_digest == digest))
    account = db.get(Account, account_id, with_for_update=True) if account_id is not None else None
    reset = db.get(PasswordReset, account_id) if account and account.active else None
    if not reset or reset.token_digest != digest or as_utc(reset.expires_at) <= datetime.now(UTC):
        raise HTTPException(400, "This password reset link is invalid or expired. Request a new one.")
    if password_hash.verify(password, account.password_hash):
        raise HTTPException(422, "Choose a password different from the current one.")
    account.password_hash = password_hash.hash(password)
    account.must_change_password = False
    account.temporary_expires_at = None
    revoke_account_sessions(db, account.id)
    record_change(db, account.id, "account.password_reset", "account", account.id)
    db.commit()
