from app.errors import BusinessRuleError


class GoalActionNotFound(BusinessRuleError):  # noqa: N818
    """Raised when a goal action does not exist or belongs to another user."""


class ActionGoalNotFound(BusinessRuleError):  # noqa: N818
    """Raised when the target goal does not exist for the current user."""


class InvalidGoalActionData(BusinessRuleError):  # noqa: N818
    """Raised when goal action fields or reorder arguments fail validation."""
