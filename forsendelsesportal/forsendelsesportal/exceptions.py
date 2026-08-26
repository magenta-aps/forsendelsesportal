class MessageException(Exception):
    def __init__(self, message: str):
        self.message = message


class EboksSendingFailed(MessageException):
    pass


class EskatMultipleObjectsReturned(MessageException):
    pass


class NotFoundException(Exception):
    def __init__(self, recipient_id: str, remote: str):
        self.recipient_id = recipient_id
        self.remote = remote

    def __str__(self):
        return f"Recipient id {self.recipient_id} was not found at {self.remote}"


class TemplateRenderError(MessageException):
    pass


class RequestError(MessageException):

    def __init__(self, message: str, exception: Exception):
        super().__init__(message)
        self.exception = exception

    def as_dict(self):
        return {"error": self.message, "cause": str(self.exception)}
