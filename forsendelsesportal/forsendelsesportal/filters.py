from django.utils.translation import gettext_lazy as _
from django_filters import ChoiceFilter, FilterSet, ModelChoiceFilter

from forsendelsesportal.models import Document, DocumentBatch, DocumentType


class DocumentBatchFilter(FilterSet):

    template_type = ChoiceFilter(
        field_name="template__type",
        choices=DocumentType.choices,
        label=_("Dokumenttype"),
    )

    tax_year = ChoiceFilter(
        label=_("Skatteår"),
        method=lambda qs, field_name, filter_value: qs.filter(
            document__tax_year=filter_value
        ).distinct("pk"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.filters["tax_year"].extra["choices"] = [
            (y, y)
            for y in Document.objects.values_list("tax_year", flat=True).distinct()
        ]


class DocumentFilter(FilterSet):
    class Meta:
        model = Document
        fields = [
            "batch",
            "status",
            "tax_year",
            "recipient_id",
        ]

    batch = ModelChoiceFilter(
        field_name="batch",
        queryset=DocumentBatch.objects.all().select_related("template"),
    )

    template_type = ChoiceFilter(
        field_name="batch__template__type",
        choices=DocumentType.choices,
        label=_("Dokumenttype"),
    )
