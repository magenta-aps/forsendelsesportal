from django.forms import FileField, ModelForm
from django.forms.widgets import FileInput
from django.utils.translation import gettext_lazy as _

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
