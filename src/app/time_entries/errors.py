from app.errors import BusinessRuleError


class TimeEntryNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a time entry belongs to another user."""


class TimeEntryGoalNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the referenced goal does not exist for the current user."""


class TimeEntryBlockNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the referenced time block does not exist for the current user."""


class TimeEntryImmutable(BusinessRuleError):  # noqa: N818
    """Raised when attempting to modify an existing time entry beyond setting deleted_at."""


class InvalidTimeEntryData(BusinessRuleError):  # noqa: N818
    """Raised when time entry fields violate domain invariants."""
