"""Define optional, replaceable external notification adapters (email, SMS, WhatsApp).

Core in-app notification workflows never require external providers. External
adapters are invoked ONLY after the owning database transaction commits.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class DeliveryMessage:
    """Standard payload passed to optional external delivery adapters."""

    notification_id: str
    recipient_user_id: str
    channel: str
    event_type: str
    title: str
    body: str
    payload: dict[str, object] = field(default_factory=dict)
    to: str | None = None  # resolved destination (e.g. WhatsApp number) when the channel needs one


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    """Outcome reported by an external notification adapter."""

    channel: str
    provider: str
    status: str  # "sent" | "skipped" | "failed"
    detail: str | None = None


class NotificationChannelAdapter(Protocol):
    """Interface that email, SMS and WhatsApp providers implement."""

    channel: str
    provider_name: str
    is_enabled: bool

    def send(self, message: DeliveryMessage) -> DeliveryResult: ...


class NoOpChannelAdapter:
    """Default zero-dependency adapter keeping external channels optional."""

    def __init__(self, channel: str, provider_name: str = "noop") -> None:
        self.channel = channel
        self.provider_name = provider_name
        self.is_enabled = False

    def send(self, message: DeliveryMessage) -> DeliveryResult:
        return DeliveryResult(
            channel=self.channel,
            provider=self.provider_name,
            status="skipped",
            detail=f"{self.channel} adapter is disabled (optional in MVP).",
        )


class NotificationAdapterRegistry:
    """Hold replaceable adapters per external delivery channel."""

    def __init__(self) -> None:
        self._adapters: dict[str, NotificationChannelAdapter] = {
            "email": NoOpChannelAdapter("email", "noop_email"),
            "sms": NoOpChannelAdapter("sms", "noop_sms"),
            "whatsapp": NoOpChannelAdapter("whatsapp", "noop_whatsapp"),
        }

    def register(self, adapter: NotificationChannelAdapter) -> None:
        self._adapters[adapter.channel] = adapter

    def reset_defaults(self) -> None:
        self._adapters = {
            "email": NoOpChannelAdapter("email", "noop_email"),
            "sms": NoOpChannelAdapter("sms", "noop_sms"),
            "whatsapp": NoOpChannelAdapter("whatsapp", "noop_whatsapp"),
        }

    def get(self, channel: str) -> NotificationChannelAdapter | None:
        return self._adapters.get(channel)

    def describe_all(self) -> list[dict[str, object]]:
        return [
            {
                "channel": adapter.channel,
                "provider": adapter.provider_name,
                "enabled": adapter.is_enabled,
            }
            for adapter in self._adapters.values()
        ]

    def dispatch(self, channels: list[str], message_factory) -> list[DeliveryResult]:
        results: list[DeliveryResult] = []
        for channel in channels:
            adapter = self._adapters.get(channel)
            if adapter is None:
                results.append(
                    DeliveryResult(
                        channel=channel,
                        provider="unknown",
                        status="skipped",
                        detail=f"No adapter registered for channel '{channel}'.",
                    )
                )
                continue
            msg = message_factory(channel)
            try:
                results.append(adapter.send(msg))
            except Exception as exc:  # pragma: no cover - defensive guard for third-party adapters
                results.append(
                    DeliveryResult(
                        channel=channel,
                        provider=adapter.provider_name,
                        status="failed",
                        detail=str(exc)[:240],
                    )
                )
        return results


adapter_registry = NotificationAdapterRegistry()
