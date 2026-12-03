"""Action guardrail: decide whether reviewed content may be sent for approval.

This only prevents unsafe content reaching the MCP server. Approval verification,
hash binding, and consumption remain solely in the MCP server.
"""

from collections.abc import Iterable
from enum import StrEnum

from app.guardrails.result import Decision, GuardrailReport


class RefusalCode(StrEnum):
    REVIEW_NOT_CONFIRMED = "REVIEW_NOT_CONFIRMED"
    BLOCKING_FINDINGS = "BLOCKING_FINDINGS"
    ACKNOWLEDGEMENT_MISMATCH = "ACKNOWLEDGEMENT_MISMATCH"


REFUSAL_MESSAGES = {
    RefusalCode.REVIEW_NOT_CONFIRMED: "The clinician must confirm review of the exact content.",
    RefusalCode.BLOCKING_FINDINGS: "Content has blocking findings and must be corrected.",
    RefusalCode.ACKNOWLEDGEMENT_MISMATCH: (
        "Acknowledged findings must exactly match the current review findings."
    ),
}


class ApprovalRefused(Exception):
    def __init__(self, code: RefusalCode, report: GuardrailReport) -> None:
        super().__init__(code.value)
        self.code = code
        self.report = report


def check_approval(
    report: GuardrailReport,
    *,
    review_confirmed: bool,
    acknowledged_finding_ids: Iterable[str],
) -> None:
    """Raise ApprovalRefused unless the content may proceed to MCP approval.

    Acknowledgements must equal the current needs_review finding IDs, which are
    recomputed from the submitted content, so any edit invalidates old ones.
    """
    if review_confirmed is not True:
        raise ApprovalRefused(RefusalCode.REVIEW_NOT_CONFIRMED, report)
    if report.decision == Decision.BLOCK:
        raise ApprovalRefused(RefusalCode.BLOCKING_FINDINGS, report)
    if frozenset(acknowledged_finding_ids) != report.review_finding_ids:
        raise ApprovalRefused(RefusalCode.ACKNOWLEDGEMENT_MISMATCH, report)
