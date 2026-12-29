from app.errors import BusinessRuleError


class WeeklyReviewNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a weekly review belongs to another user."""


class WeeklyReviewAlreadyExists(BusinessRuleError):  # noqa: N818
    """Raised when the user already has another review for the same week."""
