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
    def __init__(self, remote: str, recipient_id: str, tax_year: int | None = None):
        detail = f"(tax_year={tax_year}) " if tax_year is not None else ""
        super().__init__(
            f"Recipient id {recipient_id} {detail}was not found at {remote}"
        )
        self.recipient_id = recipient_id
        self.remote = remote


class TemplateRenderError(MessageException):
    pass


class IncorrectODTException(MessageException):
    pass


class InputDataMissingException(MessageException):
    pass


class FetchFailedException(MessageException):
    pass


class PdfRenderFailedException(MessageException):
    pass


class CannotSubmitException(MessageException):
    pass


class AlreadySubmittedException(MessageException):
    pass


class CannotApproveException(MessageException):
    pass


class AlreadyApprovedException(MessageException):
    pass


class CannotRevokeException(MessageException):
    pass
