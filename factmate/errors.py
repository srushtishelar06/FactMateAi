class ServiceError(Exception):
    """An external service failed. `message` is safe to show to the user."""

    def __init__(self, message, code="service_error"):
        super().__init__(message)
        self.message = message
        self.code = code


class InputError(ValueError):
    """The submitted content cannot be processed. The text is safe to show."""
