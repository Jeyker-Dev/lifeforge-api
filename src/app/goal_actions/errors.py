from app.errors import BusinessRuleError


class GoalActionNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a goal action belongs to another user."""


class ActionGoalNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the target goal does not exist for the current user."""
