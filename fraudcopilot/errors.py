"""Typed exceptions. Each maps to a user-visible message and a fallback/escalation path."""


class FraudCopilotError(Exception):
    """Base class."""


class ToolError(FraudCopilotError):
    pass


class ToolTimeout(ToolError):
    """A tool call exceeded its timeout after all retries."""


class ScopeViolation(ToolError):
    """Tool name/arguments fall outside the alert's scope or the version's allowlist."""

    def __init__(self, message: str, reason: str = "out_of_scope"):
        super().__init__(message)
        self.reason = reason


class RetrieverUnavailable(FraudCopilotError):
    pass


class LLMError(FraudCopilotError):
    pass


class LLMUnavailable(LLMError):
    """Network failure, 5xx, missing/invalid key, or injected outage."""


class LLMTimeout(LLMError):
    pass


class LLMAuthError(LLMUnavailable):
    pass


class LLMRateLimited(LLMError):
    pass


class LLMBadResponse(LLMError):
    """Malformed / unparseable model output."""


class CitationFailure(FraudCopilotError):
    pass


class InvalidTransition(FraudCopilotError):
    """Illegal review state-machine transition."""
