from datetime import date, datetime
from hashlib import sha256
from pathlib import Path, PurePath
from tempfile import TemporaryDirectory
from typing import Dict, Tuple

from django.conf import settings
from django.core.files.base import File
from django.db import models
from django.db.models import QuerySet
from django.db.models.enums import TextChoices
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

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
    return f"message_documents/{document.template.type}/{document.pk}.pdf"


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
    )
    template_file = models.FileField(
        null=False,
        blank=False,
        upload_to=template_path,
    )

    class Meta:
        unique_together = [("name", "type")]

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
        contexts: Dict[
            str, Dict[str, str | int | float | bool | None | date | datetime]
        ],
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
    checksum = models.BinaryField(max_length=32)
    batch = models.ForeignKey(
        DocumentBatch, null=False, blank=False, on_delete=models.CASCADE
    )
    recipient_id = models.CharField(
        max_length=10,
        db_index=True,
    )

    @property
    def template(self) -> Template:
        return self.batch.template

    @property
    def file_checksum(self) -> bytes:
        return file_checksum(self.document)


def file_checksum(file: File) -> bytes:
    digester = sha256()
    with file.open() as fp:
        digester.update(fp.read())
    return digester.digest()
