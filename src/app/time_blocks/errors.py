from app.errors import BusinessRuleError


class TimeBlockNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a time block belongs to another user."""


class TimeBlockGoalNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the referenced goal does not exist, is deleted, or belongs to another user."""


class TimeBlockGoalActionNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the referenced goal action does not exist for the current user."""


class TimeBlockGoalActionMismatch(BusinessRuleError):  # noqa: N818
    """Raised when the referenced goal action belongs to a different goal."""


class TimeBlockOverlap(BusinessRuleError):  # noqa: N818
    """Raised when an active time block overlaps another active block on the same date."""


class InvalidTimeBlockData(BusinessRuleError):  # noqa: N818
    """Raised when time block fields violate domain invariants."""
