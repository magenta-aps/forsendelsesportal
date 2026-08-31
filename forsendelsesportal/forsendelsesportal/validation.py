from django.core.exceptions import ValidationError


def validate_cpr(value: str):
    if len(value) != 10:
        raise ValidationError("CPR should be 10 letters")
    if not value.isdigit():
        raise ValidationError("CPR should contain only digits")


def validate_cvr(value: str):
    if len(value) != 8:
        raise ValidationError("CVR should be 8 letters")
    if not value.isdigit():
        raise ValidationError("CVR should contain only digits")
    if value[0] == "0":
        raise ValidationError("CVR should not start with 0")


def validate_recipient_id(value: str):
    length = len(value)
    if length == 8:
        validate_cvr(value)
    elif length == 10:
        validate_cpr(value)
    else:
        raise ValidationError("Recipient ID should be a CPR or CVR number")
