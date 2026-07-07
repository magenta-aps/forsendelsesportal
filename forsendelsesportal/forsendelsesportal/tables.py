from django.utils.translation import gettext_lazy as _
from django_tables2 import Column, Table, TemplateColumn

from forsendelsesportal.models import Template


class TemplateTable(Table):

    versions = Column(verbose_name=_("Versioner"), accessor="versions")

    operation = TemplateColumn(
        template_name="forsendelsesportal/template/list_operations.html",
        verbose_name=_("Handlinger"),
    )

    class Meta:
        model = Template
        exclude = ("id", "name", "template_file")
        orderable = False


class TemplateVersionTable(Table):

    index = Column(
        verbose_name=_("Version"),
        accessor="annotated_index",
    )
    modification_time = Column(
        verbose_name=_("Ændringsdato"),
        accessor="history_date",
    )

    operation = TemplateColumn(
        template_name="forsendelsesportal/template/detail_operations.html",
        verbose_name=_("Handlinger"),
    )

    def render_index(self, value):
        if not hasattr(self, "marked_current"):
            self.marked_current = True
            return f"{value} ({_('aktuel version')})"
        return value
