from django.forms import CharField, FileField, Form, ModelForm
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


class TemplateRenderForm(Form):
    # Define some fields
    name = CharField(
        required=False,
    )
    # TODO: Populér formen udfra de data vi ønsker man kan indsætte i skabelonen
    # Dette er givetvis baseret på hvilke felter vi får fra eSkat, Dafo, Suila osv.
