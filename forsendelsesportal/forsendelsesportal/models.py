import os
import shutil
from hashlib import sha256
from pathlib import Path, PurePath
from tempfile import TemporaryDirectory
from typing import Any, Dict, Tuple
from uuid import uuid4

from django.conf import settings
from django.core.files.base import File
from django.db import models
from django.db.models import QuerySet
from django.db.models.enums import TextChoices
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.data import EskatReportF4
from forsendelsesportal.odt import ODTUtil


class DocumentType(models.TextChoices):
    FINAL_SETTLEMENT = "FS", _("Årsopgørelse")
    TAX_CARD = "TC", _("Skattekort")
    INFORMATION_LETTER = "IL", _("Informationsbrev")
    ADVANCE_TAX_REGISTRATON = "AR", _("Forskudsopgørelse")
    TAX_RETURN = "TR", _("Selvangivelse")


class FieldType(models.TextChoices):
    STRING = "STR"
    INTEGER = "INT"
    DATE = "DAT"
    DATETIME = "DTM"


class DocumentBatchStatus(TextChoices):
    GENERATING = "g", _("Opretter")
    GENERATED = "G", _("Oprettet")
    SENDING = "s", _("Sender")
    SENT = "S", _("Sendt")


class DocumentStatus(TextChoices):
    GENERATED = "G", _("Oprettet")
    SENDING = "s", _("Sender")
    SENT = "S", _("Sendt")
    PRINTED = "P", _("Fjernprintet")
    FAILED = "F", _("Fejlet")


def template_path(template: "Template", filename: str) -> str:
    return f"message_templates/{template.type}/{filename}"


def document_path(document: "Document", filename: str) -> str:
    return f"message_documents/{document.template.type}/{uuid4()}.pdf"


class TemplateQuerySet(QuerySet):
    pass


class Template(models.Model):
    objects = TemplateQuerySet.as_manager()
    history = HistoricalRecords(related_name="history_items")
    name = models.CharField(
        null=False,
        blank=False,
        max_length=255,
    )
    type = models.CharField(
        null=False,
        blank=False,
        max_length=2,
        choices=DocumentType.choices,
        unique=True,
    )
    template_file = models.FileField(
        null=False,
        blank=False,
        upload_to=template_path,
    )

    @property
    def file_checksum(self) -> bytes:
        return file_checksum(self.template_file)

    @property
    def document_type(self) -> DocumentType:
        return DocumentType(self.type)

    def path(self, version: int | None = None) -> PurePath:
        if version is None:
            return PurePath(self.template_file.path)
        else:
            return PurePath(
                self.history.order_by("history_date")[version - 1].template_file
            )

    def full_path(self, version: int | None = None) -> Path:
        return Path(settings.MEDIA_ROOT) / self.path(version)

    def render(
        self,
        contexts: Dict[str, Dict[str, Any]],
        version: int | None = None,
    ) -> Tuple[TemporaryDirectory, Dict[str, Path]]:  # pragma: no cover
        odt_out_dir, odt_mapping = ODTUtil.render_template(
            self.full_path(version), contexts
        )
        try:
            pdf_out_dir, pdf_mapping = ODTUtil.to_pdf(odt_mapping)
        finally:
            odt_out_dir.cleanup()  # Remove odt files and temp dir
        return pdf_out_dir, pdf_mapping


class UserInputFieldQuerySet(QuerySet):
    pass


class UserInputField(models.Model):
    objects = UserInputFieldQuerySet.as_manager()
    history = HistoricalRecords()
    field_name = models.CharField(
        max_length=20,
    )
    field_type = models.CharField(
        max_length=3,
        choices=FieldType.choices,
    )
    template = models.ForeignKey(
        Template,
        null=False,
        blank=False,
        on_delete=models.CASCADE,
    )


class DocumentBatchQuerySet(QuerySet):
    pass


class DocumentBatch(models.Model):
    objects = DocumentBatchQuerySet.as_manager()
    history = HistoricalRecords()
    sent_date = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
    )
    template = models.ForeignKey(
        Template,
        on_delete=models.PROTECT,
        null=False,
        blank=False,
    )
    status = models.CharField(
        choices=DocumentBatchStatus,
        default=DocumentBatchStatus.GENERATING,
        max_length=1,
        null=False,
        blank=False,
    )

    def create_documents(
        self,
        contexts: Dict[str, Dict[str, Any]],
        tax_year: int,
        version: int | None = None,
    ):
        pdf_out_dir, pdf_mapping = self.template.render(contexts, version)
        with pdf_out_dir:
            for recipient_id, pdf_path in pdf_mapping.items():
                context = contexts[recipient_id]
                document = Document(
                    status=DocumentStatus.GENERATED,
                    tax_year=tax_year,
                    batch=self,
                    recipient_id=recipient_id,
                    eskat_registration_date=context.get("registration_date"),
                )
                document.set_document(pdf_path)
                document.save()

    def save_status(self, status: DocumentBatchStatus):
        self.status = status
        self.save(update_fields=("status",))


class DocumentQuerySet(QuerySet):
    pass


class Document(models.Model):
    objects = DocumentQuerySet.as_manager()
    history = HistoricalRecords()
    status = models.CharField(
        max_length=1,
        choices=DocumentStatus,
    )
    sent_time = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
    )
    document = models.FileField(
        null=False,
        blank=False,
        editable=False,
        upload_to=document_path,
    )
    tax_year = models.PositiveSmallIntegerField(
        null=False,
        blank=False,
    )
    batch = models.ForeignKey(
        DocumentBatch, null=False, blank=False, on_delete=models.CASCADE
    )
    recipient_id = models.CharField(
        max_length=10,
        db_index=True,
    )

    eskat_registration_date = models.DateTimeField(
        null=True,
        blank=True,
    )

    @property
    def template(self) -> Template:
        return self.batch.template

    def update_from_data(self):
        # Should query data sources, and if there is updated data
        # (compared to when the current version was generated),
        # generate a new PDF and save a new version of the Document
        context = {}
        should_rerender = False

        # Query Eskat
        eskat_client = EskatClient.from_settings()
        eskat_reports = list(
            eskat_client.get_taxcard(year=self.tax_year, cpr=self.recipient_id)
        )
        assert len(eskat_reports) == 1
        eskat_report: EskatReportF4 = eskat_reports[0]

        # Always update context, even if eskat data is not newer,
        # because another data source may trigger a rendering,
        # and we need the eskat data for that
        context.update(eskat_report.to_dict())

        if (
            self.eskat_registration_date is None
            or eskat_report.registration_date > self.eskat_registration_date
        ):
            # Fetched data is newer
            should_rerender = True
            self.eskat_registration_date = eskat_report.registration_date

        # TODO: other data sources

        if should_rerender:
            pdf_out_dir, pdf_mapping = self.batch.template.render(
                {self.recipient_id: context}
            )
            with pdf_out_dir:
                pdf_path = pdf_mapping[self.recipient_id]
                self.set_document(pdf_path)
                self.save()

    def send(self):
        # Send document to eboks, update status
        raise NotImplementedError  # pragma: no cover

    def save_status(self, status: DocumentStatus):
        self.status = status
        self.save(update_fields=("status",))

    def set_document(self, pdf_path):
        document_file_path = document_path(self, "unused")
        document_file_path_full = Path(settings.MEDIA_ROOT) / document_file_path
        os.makedirs(document_file_path_full.parent, exist_ok=True)
        shutil.move(pdf_path, document_file_path_full)
        self.document.name = document_file_path


def file_checksum(file: File) -> bytes:
    digester = sha256()
    with file.open() as fp:
        digester.update(fp.read())
    return digester.digest()
