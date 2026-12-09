from app.errors import BusinessRuleError


class HabitCheckNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a habit check-in belongs to another user."""


class HabitCheckHabitNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the referenced habit does not exist for the current user."""


class HabitCheckAlreadyExists(BusinessRuleError):  # noqa: N818
    """Raised when another check-in already exists for the same habit and date."""
