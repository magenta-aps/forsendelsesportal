import dataclasses
from datetime import datetime
from decimal import Decimal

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

from forsendelsesportal.data import DafoPerson, EskatReportF1, EskatReportF4
from forsendelsesportal.models import DocumentBatch, Template
from forsendelsesportal.validation import validate_recipient_id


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

    def __init__(self, *args, eskat_preset=None, include_extra_fields=False, **kwargs):
        if eskat_preset is None:
            eskat_preset = []
        self.eskat_preset = eskat_preset
        self.include_extra_fields = include_extra_fields
        super().__init__(*args, **kwargs)
        field_kwargs = {"required": False}
        data_classes = (EskatReportF1, EskatReportF4, DafoPerson)
        data_fields = []
        for data_class in data_classes:
            data_fields += dataclasses.fields(data_class)
        for data_field in data_fields:
            if data_field.type == int:
                form_field = IntegerField(**field_kwargs)
            elif data_field.type == Decimal:
                form_field = DecimalField(step_size=0.01, **field_kwargs)
            elif data_field.type == datetime:
                form_field = DateTimeField(**field_kwargs)
            else:
                form_field = CharField(**field_kwargs)

            self.fields[data_field.name] = form_field

        if include_extra_fields:
            for data_class in data_classes:
                for field_name in data_class.get_extra_keys():
                    self.fields[field_name] = CharField(**field_kwargs)

    eskat = DynamicField(
        ChoiceField,
        required=False,
        choices=lambda form: BLANK_CHOICE_DASH
        + [(cpr, cpr) for cpr in form.eskat_preset],
    )


class TemplatePresetForm(Form):
    eskat = CharField(
        required=False,
    )


class ActionForm(Form):
    success_url = CharField(widget=HiddenInput)


class DocumentCreateSingleForm(Form):

    def save(self):
        return DocumentBatch.objects.create(
            template=get_object_or_404(Template, type=self.cleaned_data["type"])
        )

    type = CharField()
    tax_year = IntegerField(
        validators=(MinValueValidator(2025), MaxValueValidator(3000))
    )
    recipient_id = CharField(validators=(validate_recipient_id,), required=True)
