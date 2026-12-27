"""DejaVu Ops Public Python SDK."""

from app.guardrails import (
    VERDICT_FAIL,
    VERDICT_PASS,
    VERDICT_REVIEW,
    RuleError,
    evaluate,
    validate_rule,
)
from app.guardrails.prevention import PreventionProposalError, propose_guardrail_from_memory
from app.models.incident_memory import (
    EvidenceRecommendation,
    EvidenceReference,
    IncidentMemoryRecord,
    IncidentProvenance,
    RemediationRecord,
    RemediationStatus,
    RetrievalQuery,
    VerificationStatus,
)
from app.services.adaptive_retrieval import (
    AdaptiveRetriever,
    FeedbackEntry,
    FeedbackLedger,
    FeedbackStorageError,
    RetrievalResult,
)

from .client import DejaVuClient, LocalJsonMemoryStore
from .extensions import (
    AuthorizationError,
    DejaVuError,
    EvidenceRequiredError,
    ExtensionError,
    ExtensionRegistry,
    GuardrailEvaluator,
    IncidentSource,
    MemoryStoreAdapter,
    NotificationAdapter,
    RetrievalStrategy,
    ScopeIsolationError,
)
from .guardrails import (
    ConfigThresholdEvaluator,
    DbPoolEvaluator,
    DeclarativePolicyEvaluator,
    GuardrailRegistry,
    ResourceLimitsEvaluator,
)

__version__ = "1.0.0a1"

__all__ = [
    "__version__",
    "AdaptiveRetriever",
    "AuthorizationError",
    "ConfigThresholdEvaluator",
    "DbPoolEvaluator",
    "DeclarativePolicyEvaluator",
    "DejaVuClient",
    "DejaVuError",
    "EvidenceRecommendation",
    "EvidenceReference",
    "EvidenceRequiredError",
    "ExtensionError",
    "ExtensionRegistry",
    "FeedbackEntry",
    "FeedbackLedger",
    "FeedbackStorageError",
    "GuardrailEvaluator",
    "GuardrailRegistry",
    "IncidentMemoryRecord",
    "IncidentProvenance",
    "IncidentSource",
    "LocalJsonMemoryStore",
    "MemoryStoreAdapter",
    "NotificationAdapter",
    "PreventionProposalError",
    "RemediationRecord",
    "RemediationStatus",
    "ResourceLimitsEvaluator",
    "RetrievalQuery",
    "RetrievalResult",
    "RetrievalStrategy",
    "RuleError",
    "ScopeIsolationError",
    "VERDICT_FAIL",
    "VERDICT_PASS",
    "VERDICT_REVIEW",
    "VerificationStatus",
    "evaluate",
    "propose_guardrail_from_memory",
    "validate_rule",
]
