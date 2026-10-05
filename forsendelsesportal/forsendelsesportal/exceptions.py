class MessageException(Exception):
    def __init__(self, message: str):
        self.message = message

    def __str__(self):
        return self.message


class EboksSendingFailed(MessageException):
    pass


class EskatMultipleObjectsReturned(MessageException):
    pass


class NotFoundException(MessageException):
    def __init__(self, recipient_id: str, remote: str):
        super().__init__(f"Recipient id {recipient_id} was not found at {remote}")
        self.recipient_id = recipient_id
        self.remote = remote


class TemplateRenderError(MessageException):
    pass


class IncorrectODTException(MessageException):
    pass


class InputDataMissingException(MessageException):
    pass
