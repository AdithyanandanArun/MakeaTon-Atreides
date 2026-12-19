"""Define how an RTO provider records a submission and returns a reference."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SubmissionReceipt:
    external_reference: str


class RtoGateway(Protocol):
    def record_submission(self, application_id: int, external_reference: str) -> SubmissionReceipt:
        """Record a submission and return the provider reference for the application."""
