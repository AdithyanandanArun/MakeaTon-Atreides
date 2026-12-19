"""Record references issued by an RTO outside FirstGear."""

from app.integrations.rto.gateway import RtoGateway, SubmissionReceipt


class ManualRtoGateway:
    def record_submission(self, application_id: int, external_reference: str) -> SubmissionReceipt:
        return SubmissionReceipt(external_reference=external_reference)


def get_rto_gateway() -> RtoGateway:
    return ManualRtoGateway()
