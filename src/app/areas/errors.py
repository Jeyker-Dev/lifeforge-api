from app.errors import BusinessRuleError


class AreaNotFound(BusinessRuleError):  # noqa: N818
    """Raised when an area does not exist for the current user."""
