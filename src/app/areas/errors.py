from app.errors import BusinessRuleError


class AreaNotFound(BusinessRuleError):  # noqa: N818
    """Raised when an area does not exist for the current user."""


class InvalidAreaData(BusinessRuleError):  # noqa: N818
    """Raised when area fields fail domain validation rules."""
