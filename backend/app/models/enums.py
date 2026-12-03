"""String values persisted for workflow and allergy states."""

from enum import StrEnum


class AllergyStatus(StrEnum):
    UNKNOWN = "unknown"
    NOT_DOCUMENTED = "not_documented"
    NO_KNOWN_ALLERGIES = "no_known_allergies"
    KNOWN_ALLERGY = "known_allergy"


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class FollowUpStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    PENDING_SCHEDULING = "pending_scheduling"
    SCHEDULED = "scheduled"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
