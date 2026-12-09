from app.errors import BusinessRuleError


class HabitNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a habit belongs to another user."""


class HabitGoalNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the referenced goal does not exist for the current user."""


class InvalidHabitData(BusinessRuleError):  # noqa: N818
    """Raised when habit fields fail domain validation rules."""
