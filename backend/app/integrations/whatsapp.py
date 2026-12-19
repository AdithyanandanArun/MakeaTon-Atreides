"""Opt-in WhatsApp Business Cloud API (Meta Graph) client and notification adapter.

Nothing touches the network unless ``WHATSAPP_ENABLED=true`` and the phone number ID and
access token are configured. Inbound webhooks additionally need ``WHATSAPP_APP_SECRET`` (to
verify ``X-Hub-Signature-256``) and ``WHATSAPP_VERIFY_TOKEN`` (for Meta's subscription check).

Business-initiated messages outside WhatsApp's 24-hour customer-service window must use an
approved template. When ``WHATSAPP_TEMPLATE_NAME`` is set, notifications are sent with that
template and two body parameters ``{{1}}`` = title and ``{{2}}`` = body; otherwise free-form
text is sent, which Meta only delivers inside an open conversation window.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.integrations.notifications import DeliveryMessage, DeliveryResult

GRAPH_HOST = "https://graph.facebook.com"
PROVIDER = "whatsapp_cloud"
MAX_TEXT = 4096
_WAMID = re.compile(r"[A-Za-z0-9_.:=+/-]{1,256}")


class WhatsAppError(Exception):
    """A safe, operator-facing failure; never contains tokens or raw provider bodies."""


@dataclass(frozen=True)
class WhatsAppConfig:
    phone_number_id: str
    access_token: str
    graph_version: str = "v21.0"
    template_name: str | None = None
    template_language: str = "en"
    app_secret: str | None = None
    verify_token: str | None = None
    default_country_code: str = "91"

    @classmethod
    def from_env(cls) -> WhatsAppConfig | None:
        """Return a valid configuration, or None when sending is disabled or incomplete."""
        if os.environ.get("WHATSAPP_ENABLED", "").strip().lower() != "true":
            return None
        phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
        token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "").strip()
        version = os.environ.get("WHATSAPP_GRAPH_VERSION", "v21.0").strip() or "v21.0"
        if (not re.fullmatch(r"[0-9]{5,32}", phone_id) or not token or len(token) > 4096
                or any(c in token for c in "\r\n ") or not re.fullmatch(r"v[0-9]{1,3}\.[0-9]{1,2}", version)):
            return None
        template = os.environ.get("WHATSAPP_TEMPLATE_NAME", "").strip() or None
        if template and not re.fullmatch(r"[a-z0-9_]{1,512}", template):
            return None
        return cls(
            phone_number_id=phone_id, access_token=token, graph_version=version,
            template_name=template,
            template_language=os.environ.get("WHATSAPP_TEMPLATE_LANGUAGE", "en").strip() or "en",
            app_secret=os.environ.get("WHATSAPP_APP_SECRET", "").strip() or None,
            verify_token=os.environ.get("WHATSAPP_VERIFY_TOKEN", "").strip() or None,
            default_country_code=os.environ.get("WHATSAPP_DEFAULT_COUNTRY_CODE", "91").strip() or "91",
        )


def webhook_secrets() -> tuple[str | None, str | None]:
    """App secret and verify token for inbound webhooks (independent of outbound sending)."""
    return (os.environ.get("WHATSAPP_APP_SECRET", "").strip() or None,
            os.environ.get("WHATSAPP_VERIFY_TOKEN", "").strip() or None)


def normalize_number(raw: str | None, default_country_code: str = "91") -> str | None:
    """Return a WhatsApp ``to`` value (E.164 digits without '+') or None if unusable."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = default_country_code + digits
    return digits if re.fullmatch(r"[1-9][0-9]{7,14}", digits) else None


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """Check Meta's ``X-Hub-Signature-256: sha256=<hex>`` over the exact request bytes."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256=").strip().lower())


def _template_text(value: str, limit: int) -> str:
    # Template parameters may not contain newlines, tabs or more than four consecutive spaces.
    return re.sub(r"\s+", " ", value).strip()[:limit] or "-"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class WhatsAppClient:
    """Minimal Graph API sender. ``opener`` is injectable so tests never reach the network."""

    def __init__(self, config: WhatsAppConfig, opener=None):
        self.config = config
        self._opener = opener or build_opener(_NoRedirect())

    @property
    def url(self) -> str:
        return f"{GRAPH_HOST}/{self.config.graph_version}/{self.config.phone_number_id}/messages"

    def send_text(self, to: str, body: str) -> str:
        return self._post({
            "messaging_product": "whatsapp", "recipient_type": "individual", "to": to,
            "type": "text", "text": {"preview_url": False, "body": body.strip()[:MAX_TEXT]},
        })

    def send_template(self, to: str, params: list[str]) -> str:
        if not self.config.template_name:
            raise WhatsAppError("No WhatsApp template is configured.")
        return self._post({
            "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "template",
            "template": {
                "name": self.config.template_name,
                "language": {"code": self.config.template_language},
                "components": [{"type": "body", "parameters": [
                    {"type": "text", "text": _template_text(p, 1024)} for p in params
                ]}],
            },
        })

    def _post(self, payload: dict) -> str:
        request = Request(self.url, data=json.dumps(payload).encode(), method="POST", headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {self.config.access_token}",
        })
        try:
            with self._opener.open(request, timeout=10) as response:
                raw = response.read(65537)
                if response.status not in (200, 201) or len(raw) > 65536:
                    raise WhatsAppError("WhatsApp returned an unexpected response.")
            data = json.loads(raw)
        except HTTPError as error:
            raise WhatsAppError(f"WhatsApp rejected the message ({_graph_error(error)}).") from None
        except (URLError, TimeoutError, OSError, ValueError, UnicodeError):
            raise WhatsAppError("WhatsApp request failed.") from None
        messages = data.get("messages") if isinstance(data, dict) else None
        ref = messages[0].get("id") if isinstance(messages, list) and messages and isinstance(messages[0], dict) else None
        if not isinstance(ref, str) or not _WAMID.fullmatch(ref):
            raise WhatsAppError("WhatsApp returned an unexpected response.")
        return ref


def _graph_error(error: HTTPError) -> str:
    """Expose only Meta's numeric error code, never message text that could echo input."""
    try:
        body = json.loads(error.read(16384))
        code = body.get("error", {}).get("code")
        return f"HTTP {error.code}, code {int(code)}" if code is not None else f"HTTP {error.code}"
    except (ValueError, TypeError, AttributeError, OSError):
        return f"HTTP {error.code}"


class WhatsAppChannelAdapter:
    """NotificationChannelAdapter for the ``whatsapp`` channel.

    The dispatcher resolves the recipient's number into ``DeliveryMessage.to`` and has already
    checked the learner's WhatsApp consent before calling ``send``.
    """

    channel = "whatsapp"
    provider_name = PROVIDER

    def __init__(self, client: WhatsAppClient):
        self.client = client
        self.is_enabled = True

    def send(self, message: DeliveryMessage) -> DeliveryResult:
        if not message.to:
            return DeliveryResult(self.channel, self.provider_name, "skipped", "No WhatsApp number on file.")
        try:
            if self.client.config.template_name:
                ref = self.client.send_template(message.to, [message.title, message.body])
            else:
                ref = self.client.send_text(message.to, f"*{message.title}*\n{message.body}")
        except WhatsAppError as error:
            return DeliveryResult(self.channel, self.provider_name, "failed", str(error))
        return DeliveryResult(self.channel, self.provider_name, "sent", f"wamid:{ref}"[:240])


def configured_client(opener=None) -> WhatsAppClient | None:
    config = WhatsAppConfig.from_env()
    return WhatsAppClient(config, opener) if config else None


def register_from_env(registry) -> bool:
    """Register the live adapter on ``registry`` when configured; keep the no-op otherwise."""
    client = configured_client()
    if client is None:
        return False
    registry.register(WhatsAppChannelAdapter(client))
    return True
