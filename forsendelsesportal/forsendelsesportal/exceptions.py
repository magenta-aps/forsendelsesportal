class MessageException(Exception):
    def __init__(self, message: str):
        self.message = message


class EboksSendingFailed(MessageException):
    pass


class EskatMultipleObjectsReturned(MessageException):
    pass
