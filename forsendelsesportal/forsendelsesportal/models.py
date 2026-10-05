import os
import shutil
from datetime import datetime
from hashlib import sha256
from pathlib import Path, PurePath
from tempfile import TemporaryDirectory
from typing import Any, Dict, List, Tuple, Type
from uuid import uuid4

from django.conf import settings
from django.core.files.base import File
from django.db import models
from django.db.models import QuerySet
from django.db.models.enums import TextChoices
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eboks import (
    EboksClient,
    EboksMessageType,
    MessageFailureException,
)
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.odt import ODTUtil
from forsendelsesportal.util import dict_merge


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
    QUEUED = "q", _("I afsendelseskø")
    SENDING = "s", _("Sender")
    SENT = "S", _("Sendt")
    PRINT_QUEUED = "p", _("I kø til fjernprint")
    PRINTED = "P", _("Fjernprintet")
    FAILED = "F", _("Fejlet")


def template_path(template: "Template", filename: str) -> str:
    return f"message_templates/{template.type}/{filename}"


def document_path(document: "Document", filename: str) -> str:
    return f"message_documents/{document.template.type}/{uuid4()}.pdf"


class TemplateQuerySet(QuerySet):
    pass


class Template(models.Model):

    class Meta:
        permissions = [
            ("list_template", "Can view lists of templates"),
        ]

    objects = TemplateQuerySet.as_manager()
    history = HistoricalRecords(related_name="history_items")
    name = models.CharField(
        null=False,
        blank=False,
        max_length=255,
    )
    type = models.CharField(
        verbose_name=_("Dokumenttype"),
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

    @property
    def version_count(self) -> int:
        return self.history.count()

    def get_document_fields(self) -> Dict[str, Type]:
        return ODTUtil.get_fields(self.full_path())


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

    class Meta:
        permissions = [
            (
                "create_from_link_documentbatch",
                "Can access the page where a document batch "
                "is created by url parameters",
            ),
            ("list_documentbatch", "Can view lists of documentbatches"),
        ]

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
    template_version = models.IntegerField(
        null=False,
    )
    # TODO: Dette felt bør fjernes.
    #  Enkeltdokumenter har deres egen status, og vi risikerer mismatch
    #  (f.eks. hvis documenter i dette batch har forskellig status,
    #  hvad skal batchens status være?)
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
        if version is None:
            version = self.template_version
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
        self.save_status(DocumentBatchStatus.GENERATED)

    def save_status(self, status: DocumentBatchStatus):
        self.status = status
        self.save(update_fields=("status",))

    def __str__(self):
        return f"DocumentBatch {self.pk} ({DocumentType(self.template.type).label})"


class DocumentQuerySet(QuerySet):
    pass


class Document(models.Model):

    class Meta:
        permissions = [
            ("send_document", "Can send documents to eboks"),
            ("list_document", "Can view lists of documents"),
        ]

    objects = DocumentQuerySet.as_manager()
    history = HistoricalRecords()
    status = models.CharField(
        verbose_name=_("Status"),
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
        verbose_name=_("Skatteår"),
        null=False,
        blank=False,
    )
    batch = models.ForeignKey(  # TODO: annoteret m2m, med version
        DocumentBatch,
        null=False,
        blank=False,
        on_delete=models.CASCADE,
        verbose_name=_("Dokumentbundt"),
    )
    recipient_id = models.CharField(
        verbose_name=_("Modtager"),
        max_length=10,
        db_index=True,
    )

    eskat_registration_date = models.DateTimeField(
        null=True,
        blank=True,
    )
    version = models.IntegerField(
        # A 'version' refers to a group of historical document items.
        # You can save a Document with a new status, and it creates a new
        # historical object, but the version is unchanged.
        # We only update the version if we create a new pdf file for this document,
        # so that each version refers to a group of history with a common file
        default=1
    )

    @property
    def template(self) -> Template:
        return self.batch.template

    @property
    def pdf_data(self):
        with self.document.open("rb") as fp:
            return fp.read()

    @property
    def eboks_title(self):
        document_type = self.template.type
        year = self.tax_year
        if document_type == DocumentType.FINAL_SETTLEMENT:
            return f"Slutopgørelse {year}"
        if document_type == DocumentType.ADVANCE_TAX_REGISTRATON:
            return f"Forskudsopgørelse {year}"
        if document_type == DocumentType.INFORMATION_LETTER:
            return f"Informationsbrev {year}"
        if document_type == DocumentType.TAX_CARD:
            return f"Skattekort {year}"
        if document_type == DocumentType.TAX_RETURN:
            return f"Returopgørelse {year}"
        raise ValueError(f"Document type '{document_type}' is not a valid DocumentType")

    def update_from_data(self) -> "Tuple[Document, bool]":
        # Should query data sources, and if there is updated data
        # (compared to when the current version was generated),
        # generate a new PDF and save a new version of the Document
        contexts = []
        should_rerender = False
        new_eskat_registration_date = None

        # Query Eskat
        eskat_client = EskatClient.from_settings()
        eskat_report = eskat_client.fetch(
            id=self.recipient_id, year=self.tax_year, type="taxcard"
        )

        # Always update context, even if eskat data is not newer,
        # because another data source may trigger a rendering,
        # and we need the eskat data for that
        contexts.append(eskat_report.to_dict())

        if hasattr(eskat_report, "registration_date") and (
            self.eskat_registration_date is None
            or eskat_report.registration_date > self.eskat_registration_date
        ):
            # Fetched data is newer
            should_rerender = True
            new_eskat_registration_date = eskat_report.registration_date
            print(
                f"{eskat_report.registration_date} > {self.eskat_registration_date},"
                f" creating new document"
            )
        else:
            print(
                f"{getattr(eskat_report, 'registration_date')} <= "
                f"{self.eskat_registration_date}, NOT creating new document"
            )

        if should_rerender:
            # Query Datafordeler
            datafordeler_client: DafoClient = DafoClient.from_settings()
            dafo_item = datafordeler_client.fetch(id=self.recipient_id)
            contexts.append(dafo_item.to_dict())

        context = dict_merge(*contexts)

        if should_rerender:
            template = self.batch.template
            batch = DocumentBatch.objects.create(
                template=template,
                template_version=template.version_count,
            )
            pdf_out_dir, pdf_mapping = batch.template.render(
                contexts={self.recipient_id: context},
                version=batch.template_version,
            )

            with pdf_out_dir:
                pdf_path: Path = pdf_mapping[self.recipient_id]
                new_document = Document(
                    status=DocumentStatus.GENERATED,
                    sent_time=None,
                    version=self.version + 1,
                    tax_year=self.tax_year,
                    recipient_id=self.recipient_id,
                    batch=batch,
                    eskat_registration_date=new_eskat_registration_date,
                )
                new_document.set_document(pdf_path)
                new_document.save()
                print(f"Created new document {new_document.pk}")
                return new_document, True
        else:
            return self, False

    def send(self, client: EboksClient | None = None):
        # Send document to eboks, update status
        message = EboksMessage.objects.create(document=self)
        self.save_status(DocumentStatus.SENDING)
        try:
            message.send(client)
        finally:
            self.update_from_eboksmessage(message)

    def update_from_eboksmessage(self, message: "EboksMessage"):
        if self.status == DocumentStatus.SENDING:
            try:
                self.status = message.status
                if message.status in (
                    DocumentStatus.PRINTED,
                    DocumentStatus.PRINT_QUEUED,
                    DocumentStatus.SENT,
                ):
                    self.sent_time = message.sent_time
                    if self.batch.document_set.count() == 1:
                        self.batch.save_status(DocumentBatchStatus.SENT)
            finally:
                self.save(
                    update_fields=(
                        "status",
                        "sent_time",
                    )
                )

    @property
    def this_version_sent(self) -> bool:
        return self.status in (
            DocumentStatus.SENDING,
            DocumentStatus.SENT,
            DocumentStatus.PRINT_QUEUED,
            DocumentStatus.SENDING,
            DocumentStatus.PRINTED,
        )

    @property
    def prior_version_sent(self) -> bool:
        return self.versions.filter(
            version__lt=self.version,
            status__in=(
                DocumentStatus.SENDING,
                DocumentStatus.SENT,
                DocumentStatus.PRINT_QUEUED,
                DocumentStatus.SENDING,
                DocumentStatus.PRINTED,
            ),
        ).exists()

    def save_status(self, status: DocumentStatus):
        self.status = status
        self.save(update_fields=("status",))

    @property
    def status_object(self) -> DocumentStatus:
        return DocumentStatus(self.status)

    @property
    def latest_generated(self) -> datetime:
        return self.history.last().history_date

    def set_document(self, pdf_path):
        document_file_path = document_path(self, "unused")
        document_file_path_full = Path(settings.MEDIA_ROOT) / document_file_path
        os.makedirs(document_file_path_full.parent, exist_ok=True)
        shutil.move(pdf_path, document_file_path_full)
        self.document.name = document_file_path

    def path(self, version: int | None = None) -> PurePath:
        if version is None:
            return PurePath(self.document.path)
        else:
            history_document = (
                self.history.filter(version=version).order_by("-history_date").first()
            )
            if history_document is None:
                raise IndexError(version)
            return Path(settings.MEDIA_ROOT) / PurePath(history_document.document)

    @property
    def versions(self):
        return Document.objects.filter(
            recipient_id=self.recipient_id,
            tax_year=self.tax_year,
            batch__template=self.template,
        ).order_by("version")


class EboksMessage(EboksMessageType, models.Model):
    class Meta:
        permissions = [
            ("list_eboksmessage", "Can view lists of eboks messages"),
        ]

    document = models.ForeignKey(
        Document, null=False, blank=False, on_delete=models.CASCADE
    )
    document_version = models.IntegerField(default=1)  # TODO Sæt data i dette felt
    sent_time = models.DateTimeField(
        auto_now_add=True,
        null=False,
        blank=False,
        db_index=True,
    )
    message_id = models.CharField(
        max_length=40,
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=1,
        choices=DocumentStatus,
    )
    post_processing_status = models.CharField(
        choices=(
            ("", ""),
            ("pending", _("Afventer processering")),
            ("address resolved", _("Fundet gyldig postadresse")),
            ("address not found", _("Ingen gyldig postadresse")),
            ("remote printed", _("Overført til fjernprint")),
        ),
        default="",
        blank=True,
        max_length=20,
    )

    @property
    def title(self):
        return self.document.eboks_title

    @property
    def pdf_data(self):
        return self.document.pdf_data

    @property
    def recipient_id(self):
        return self.document.recipient_id

    def send(self, client: EboksClient | None = None):
        email_instead = settings.EBOKS["email_instead"]  # type: ignore[misc]
        if email_instead:  # pragma: no cover
            EboksClient.email(self)
            self.status = DocumentStatus.SENT
            self.save(update_fields=("status",))
            return

        if client is None:
            with EboksClient.from_settings() as client:
                self.send(client)
        else:
            self.status = DocumentStatus.SENDING
            try:
                message_id, response = client.send_message(self, retries=5)
                self.message_id = message_id
            except MessageFailureException as e:
                self.status = DocumentStatus.FAILED
                self.message_id = e.message_id
                raise
            else:
                response_json = response.json()
                self.message_id = response_json["message_id"]
                recipient = response_json["recipients"][0]
                if recipient["post_processing_status"] == "":
                    self.status = DocumentStatus.SENT
                else:
                    self.status = DocumentStatus.PRINT_QUEUED
            finally:
                self.save(update_fields=("status", "message_id"))

    @staticmethod
    def update_final_statuses(client: EboksClient | None = None):
        qs = EboksMessage.objects.filter(status=DocumentStatus.PRINT_QUEUED)
        if qs.exists():
            if client is None:
                client = EboksClient.from_settings()
            messages: Dict[str, EboksMessage] = {
                message.message_id: message
                for message in qs
                if message.message_id is not None
            }
            data: List[Dict[str, Any]] = client.get_recipient_status(
                list(messages.keys())
            )
            for response_message in data:
                message_id = response_message["message_id"]
                message = messages[message_id]
                recipient = response_message["recipients"][0]
                post_processing_status = recipient["post_processing_status"]
                if post_processing_status != "pending":
                    message.post_processing_status = post_processing_status
                    if post_processing_status == "remote printed":
                        message.status = DocumentStatus.PRINTED
                    elif post_processing_status == "address not found":
                        message.status = DocumentStatus.FAILED
                    message.save(
                        update_fields=[
                            "status",
                            "post_processing_status",
                        ]
                    )
                    message.document.update_from_eboksmessage(message)


def file_checksum(file: File) -> bytes:
    digester = sha256()
    with file.open() as fp:
        digester.update(fp.read())
    return digester.digest()
