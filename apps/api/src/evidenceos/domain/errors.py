class DomainError(Exception):
    """An expected domain-level error."""


class InvalidProjectTitle(DomainError):
    """Raised for project titles that do not meet business constraints."""


class ProjectNotFound(DomainError):
    """Raised when a project identifier cannot be resolved."""


class InvalidDoi(ValueError):
    """Supplied identifier does not match DOI format."""


class InvalidSearchQuery(ValueError):
    """Invalid academic search arguments."""


class AcademicProviderError(RuntimeError):
    """External academic metadata provider failed or returned bad data."""


class AcademicConfigurationError(RuntimeError):
    """Required academic provider configuration is missing."""


class LiteratureEntryNotFound(DomainError):
    """No literature analysis was found within the specified project."""


class InvalidResearchWorkspace(DomainError):
    """A research workspace operation is invalid or not permitted."""


class InvalidMembershipChange(DomainError):
    """A membership mutation violates owner protection or transfer policy."""


class CitationRevisionConflict(InvalidResearchWorkspace):
    """The citation snapshot changed or reached its revision limit."""


class AcademicProviderDataError(AcademicProviderError):
    """The provider answered, but not with a usable result for this request.

    Examples: an alias DOI redirect, HTTP 400/404/410/422, a record whose
    reported DOI differs, or one record over a size budget. This says nothing
    about provider health, so circuit breakers must not count it: otherwise
    one user's input could isolate the provider for everyone.
    """


class AcademicProviderCircuitOpen(AcademicProviderError):
    """A provider is temporarily isolated after repeated upstream failures."""

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Academic provider temporarily unavailable; retry later.")
        self.retry_after_seconds = retry_after_seconds


class AcademicProviderBusy(RuntimeError):
    """Local provider admission capacity is exhausted, not an upstream failure."""

    def __init__(self) -> None:
        super().__init__("Academic provider capacity temporarily exhausted; retry later.")
