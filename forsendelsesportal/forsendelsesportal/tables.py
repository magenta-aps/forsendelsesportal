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


class DocumentBatchTable(Table):
    id = Column(
        verbose_name="ID",
        accessor="pk",
    )
    count_documents = Column(
        verbose_name=_("Antal dokumenter"),
        accessor="document_count",
    )
    sent_date = Column(verbose_name=_("Afsendt"))
    template = Column(
        verbose_name=_("Skabelon"),
        accessor="template__type",
    )
    status = Column(verbose_name=_("Status"))
    operation = TemplateColumn(
        template_name="forsendelsesportal/documentbatch/operations.html",
        verbose_name=_("Handlinger"),
        orderable=False,
    )


class DocumentTable(Table):
    batch = Column(
        verbose_name=_("Dokumentbundt"),
    )
    status = Column(verbose_name=_("Status"))
    sent_time = Column(verbose_name=_("Afsendt tidspunkt"))
    sendings = Column(
        verbose_name=_("Antal afsendelser"),
        accessor="eboks_message_count",
    )
    tax_year = Column(verbose_name=_("Skatteår"))
    recipient_id = Column(verbose_name=_("Modtager"))
    operation = TemplateColumn(
        template_name="forsendelsesportal/document/operations.html",
        verbose_name=_("Handlinger"),
        orderable=False,
    )


class EboksMessageTable(Table):
    status = Column(
        verbose_name=_("Status"),
    )
    sent_time = Column(
        verbose_name=_("Afsendt tidspunkt"),
    )
    message_id = Column(
        verbose_name=_("Besked-ID"),
    )
    post_processing_status = Column(
        verbose_name=_("Fjernprintsstatus"),
    )
