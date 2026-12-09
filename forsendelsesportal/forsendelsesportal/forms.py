from typing import Dict, List

from django.core.validators import MaxValueValidator, MinValueValidator
from django.forms import (
    CharField,
    FileField,
    Form,
    ModelChoiceField,
    ModelForm,
    NumberInput,
)
from django.forms.fields import (
    BooleanField,
    ChoiceField,
    DateField,
    DecimalField,
    Field,
    IntegerField,
)
from django.forms.widgets import DateInput as DjangoDateInput
from django.forms.widgets import (
    FileInput,
    HiddenInput,
    Select,
)
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from dynamic_forms import DynamicField, DynamicFormMixin

from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.models import DocumentBatch, DocumentType, Template
from forsendelsesportal.validation import validate_recipient_id


class TemplateChoiceField(ModelChoiceField):
    def label_from_instance(self, obj: Template):
        return obj.document_type.label


class DateInput(DjangoDateInput):
    input_type = "date"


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


class TemplateCreateForm(DynamicFormMixin, ModelForm):
    class Meta:
        model = Template
        fields = (
            "type",
            "template_file",
        )

    @staticmethod
    def available_types():
        return sorted(
            [
                (document_type.value, document_type.label)
                for document_type in set(DocumentType)
                - set(Template.objects.values_list("type", flat=True).distinct())
            ],
            key=lambda pair: pair[1],
        )

    type = DynamicField(
        ChoiceField,
        label=_("Dokumenttype"),
        choices=lambda form: form.available_types(),
    )
    template_file = FileField(
        label=_("Dokument"),
        widget=FileInput(
            attrs={"class": "form-control", "accept": ".odt", "required": "true"}
        ),
        required=True,
    )

    def save(self, commit=True):
        self.instance.name = self.instance.template_file.name.rsplit(".")[0]
        return super().save(commit)


class TemplateRenderForm(DynamicFormMixin, Form):

    def __init__(self, template: Template, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.template = template
        template_fields: Dict[str, type] = template.get_document_fields()
        cpr_choices = EskatClient.get_dummy_cprs()
        for field_name, field_type in template_fields.items():
            form_field: Field
            if field_name == "cpr":
                form_field = CharField(
                    required=True,
                    widget=Select(choices=((cpr, cpr) for cpr in cpr_choices)),
                )
            elif field_name == "generated_date":
                form_field = DateField(required=False)
            elif field_type == float:
                form_field = DecimalField(step_size=0.01, required=False)
            else:
                form_field = CharField(required=False)
            self.fields[field_name] = form_field


class TemplatePresetForm(Form):
    cpr = CharField(
        required=False,
    )


class ActionForm(Form):
    success_url = CharField(widget=HiddenInput)


class DocumentCreateSingleForm(Form):

    def save(self):
        template = get_object_or_404(Template, type=self.cleaned_data["type"])
        return DocumentBatch.objects.create(
            template=template,
            template_version=template.version_count,
        )

    type = CharField()
    tax_year = IntegerField(
        validators=(MinValueValidator(2025), MaxValueValidator(2100))
    )
    recipient_id = CharField(validators=(validate_recipient_id,), required=True)


class BatchJobCreateForm(ModelForm):
    class Meta:
        model = DocumentBatch
        fields = ["template"]
        labels = {"template": _("Skabelon")}
        field_classes = {"template": TemplateChoiceField}
        widgets = {
            "template": Select(
                attrs={
                    "data-required-message": _("Vælg en dokumenttype fra listen"),
                }
            )
        }

    tax_year = IntegerField(
        label=_("Skatteår"),
        validators=(MinValueValidator(2025), MaxValueValidator(3000)),
        widget=NumberInput(
            attrs={
                "data-required-message": _("Vælg et skatteår"),
                "data-use-in-preview": "true",
            }
        ),
    )
    recipient_ids = CharField(widget=HiddenInput)

    @property
    def recipient_id_list(self) -> List[str]:
        return list(
            filter(
                lambda id: len(id) > 0, self.cleaned_data["recipient_ids"].split(",")
            )
        )

    # Felter til brugerdefinerede data
    custom_fields = ("generated_date",)
    generated_date = DateField(
        widget=DateInput(attrs={"data-use-in-preview": "true"}), required=False
    )


class DocumentBatchSubmitForApproveForm(Form):
    revoke = BooleanField(required=False)


class DocumentBatchApproveForm(Form):
    revoke = BooleanField(required=False)


class DocumentBatchEboksTitleForm(ModelForm):
    class Meta:
        model = DocumentBatch
        fields = ["eboks_title"]
