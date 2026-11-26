from app.errors import BusinessRuleError


class GoalNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a goal does not exist or belongs to another user."""


class GoalAreaNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the target area does not exist for the current user."""


class InvalidGoalData(BusinessRuleError):  # noqa: N818
    """Raised when goal fields fail domain validation rules."""
