from django.utils.translation import gettext_lazy as _
from django_tables2 import Column, TemplateColumn, tables

from forsendelsesportal.models import Template


class TemplateTable(tables.Table):

    versions = Column(verbose_name=_("Versioner"), accessor="versions")

    operation = TemplateColumn(
        template_name="forsendelsesportal/template/operations.html",
        verbose_name=_("Handlinger"),
    )

    class Meta:
        model = Template
        exclude = ("id", "name", "template_file", "modification_time")
        orderable = False
