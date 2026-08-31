import dataclasses
from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db.models import BLANK_CHOICE_DASH
from django.forms import CharField, FileField, Form, ModelForm
from django.forms.fields import (
    ChoiceField,
    DateTimeField,
    DecimalField,
    IntegerField,
)
from django.forms.widgets import FileInput, HiddenInput
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from dynamic_forms import DynamicField, DynamicFormMixin

from forsendelsesportal.data import EskatReportF4
from forsendelsesportal.models import DocumentBatch, Template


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


class TemplateForm(ModelForm):
    class Meta:
        model = Template
        fields = ("template_file",)

    template_file = FileField(
        label=_("Indlæs ny version"),
        widget=FileInput(
            attrs={"class": "form-control", "accept": ".odt", "required": "true"}
        ),
        required=True,
    )


class TemplateRenderForm(DynamicFormMixin, Form):

    def __init__(self, *args, **kwargs):
        self.eskat_preset = kwargs.pop("eskat_preset", [])
        super().__init__(*args, **kwargs)
        field_kwargs = {"required": False}
        for data_field in dataclasses.fields(EskatReportF4):
            if data_field.type == int:
                form_field = IntegerField(**field_kwargs)
            elif data_field.type == Decimal:
                form_field = DecimalField(step_size=0.01, **field_kwargs)
            elif data_field.type == datetime:
                form_field = DateTimeField(**field_kwargs)
            else:
                form_field = CharField(**field_kwargs)

            self.fields[data_field.name] = form_field

    eskat = DynamicField(
        ChoiceField,
        required=False,
        choices=lambda form: BLANK_CHOICE_DASH
        + [(cpr, cpr) for cpr in form.eskat_preset],
    )
    name = CharField(
        required=False,
    )


class TemplatePresetForm(Form):
    eskat = CharField(
        required=False,
    )


class ActionForm(Form):
    success_url = CharField(widget=HiddenInput)


class DocumentSingleBatchForm(Form):

    def save(self):
        return DocumentBatch.objects.create(
            template=get_object_or_404(Template, type=self.cleaned_data["type"])
        )

    type = CharField()
    tax_year = IntegerField(
        validators=(MinValueValidator(2025), MaxValueValidator(3000))
    )
    recipient_id = CharField(validators=(validate_recipient_id,), required=True)
