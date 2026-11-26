from app.errors import BusinessRuleError


class ApiTokenNotFound(BusinessRuleError):  # noqa: N818
    """Raised when an API token does not exist for the owning user."""


class ApiTokenUserNotFound(BusinessRuleError):  # noqa: N818
    """Raised when creating an API token for a missing or inactive user."""


class InvalidApiTokenName(BusinessRuleError):  # noqa: N818
    """Raised when an API token name is empty or exceeds the maximum length."""
