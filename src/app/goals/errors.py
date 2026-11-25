from app.errors import BusinessRuleError


class GoalNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a goal belongs to another user."""


class GoalAreaNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the target area does not exist for the current user."""
