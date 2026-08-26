import dataclasses
from datetime import datetime
from decimal import Decimal

from django.db.models import BLANK_CHOICE_DASH
from django.forms import CharField, FileField, Form, ModelForm
from django.forms.fields import ChoiceField, DateTimeField, DecimalField, IntegerField
from django.forms.widgets import FileInput, HiddenInput
from django.utils.translation import gettext_lazy as _
from dynamic_forms import DynamicField, DynamicFormMixin

from forsendelsesportal.data import EskatReportF4
from forsendelsesportal.models import Template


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
    eskat_recipient_id = CharField(
        required=False,
    )


class ActionForm(Form):
    success_url = CharField(widget=HiddenInput)
