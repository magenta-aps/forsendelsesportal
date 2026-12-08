import logging
import os
import pickle
import shutil
import tempfile
import zipfile
from collections import defaultdict
from dataclasses import field
from datetime import date, datetime
from functools import cached_property
from hashlib import sha256
from pathlib import Path, PurePath
from traceback import TracebackException, print_tb
from typing import Any, Dict, Iterable, List, Optional, Tuple, Type, cast
from uuid import uuid4

import django_rq
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from dataclass_wizard import DataclassWizard
from django.conf import settings
from django.core.exceptions import MultipleObjectsReturned
from django.core.files.base import File
from django.db import models
from django.db.models import Max, Min, QuerySet
from django.db.models.enums import TextChoices
from django.utils.translation import gettext_lazy as _
from django_rq import get_connection
from limiters import SyncSemaphore
from login.models import User, UserQuerySet
from redis import Redis
from rq.job import Dependency, Job, get_current_job
from simple_history.models import HistoricalRecords
from watchdog.events import FileClosedEvent
from watchdog.observers import Observer

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eboks import (
    EboksClient,
    EboksMessageType,
    MessageFailureException,
)
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.exceptions import (
    AlreadyApprovedException,
    AlreadySubmittedException,
    CannotApproveException,
    CannotRevokeException,
    CannotSubmitException,
    EboksSendingFailed,
    InputDataMissingException,
    MessageException,
    NotFoundException,
    PdfRenderFailedException,
)
from forsendelsesportal.odt import ODTUtil
from forsendelsesportal.util import (
    RunningFileCounter,
    TaggedJSONDecoder,
    TaggedJSONEncoder,
    dict_merge,
)


class DocumentType(models.TextChoices):
    ADVANCE_TAX_REGISTRATION = "AR", _("Forskudsskema - F1")
    TAX_CARD = "TC", _("Skattekort - F4")
    SECONDARY_TAX_CARD = "SC", _("Bikort - F5")
    LANDING_TAX_CARD = "LC", _("Indhandlingstrækkort - F10")
    FINAL_SETTLEMENT = "FS", _("Årsopgørelse")
    INFORMATION_LETTER = "IL", _("Informationsbrev")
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
    ) -> Tuple[Path, Dict[str, Path]]:  # pragma: no cover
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

    def set_template_file(self, odt_path):
        template_file_path = template_path(self, str(uuid4()) + ".odt")
        template_file_path_full = Path(settings.MEDIA_ROOT) / template_file_path
        os.makedirs(template_file_path_full.parent, exist_ok=True)
        shutil.copy(odt_path, template_file_path_full)
        self.template_file.name = template_file_path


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
            ("submit_documentbatch", "Can submit batches for approval"),
            ("approve_documentbatch", "Can approve batches"),
            ("send_documentbatch", "Can send batches"),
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

    creator = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        related_name="created_batch",
    )
    submitted_by = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        related_name="submits",
    )
    approved_by = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        related_name="approves",
    )
    eboks_title = models.CharField(max_length=60, null=False, default="")

    def create_documents(
        self,
        contexts: Dict[str, Dict[str, Any]],
        tax_year: int,
        version: int | None = None,
    ):
        if version is None:
            version = self.template_version
        pdf_out_dir, pdf_mapping = self.template.render(contexts, version)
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
        for file in pdf_out_dir.iterdir():
            file.unlink()
        pdf_out_dir.rmdir()
        self.save_status(DocumentBatchStatus.GENERATED)

    def save_status(self, status: DocumentBatchStatus):
        self.status = status
        self.save(update_fields=("status",))

    def submit_for_approval(self, user: User, revoke: bool = False):
        if revoke:
            if self.submitted_by is None:
                raise CannotRevokeException(
                    f"DocumentBatch {self.pk} was not submitted for approval, "
                    f"cannot revoke"
                )
            elif user in self.submitters:
                self.submitted_by = None
                self.save(update_fields=("submitted_by",))
            else:
                raise CannotRevokeException(
                    f"DocumentBatch {self.pk} cannot be revoked by user {user.username}"
                )
        else:
            if user in self.submitters:
                if self.submitted_by is None:
                    self.submitted_by = user
                    self.save(update_fields=("submitted_by",))
                else:
                    raise AlreadySubmittedException(
                        f"DocumentBatch {self.pk} is already submitted for approval"
                    )
            else:
                raise CannotSubmitException(
                    f"DocumentBatch {self.pk} cannot be submitted "
                    f"by user {user.username}"
                )

    def approve(self, user: User, revoke: bool = False):
        if revoke:
            if self.approved_by is None:
                raise CannotRevokeException(
                    f"DocumentBatch {self.pk} was not approved, cannot revoke"
                )
            elif user in self.approvers:
                self.approved_by = None
                self.save(update_fields=("approved_by",))
            else:
                raise CannotRevokeException(
                    f"DocumentBatch {self.pk} cannot be revoked by user {user.username}"
                )
        else:
            if self.submitted_by is None:
                raise CannotApproveException(
                    f"DocumentBatch {self.pk} was not submitted for approval, "
                    f"cannot approve"
                )
            elif user in self.approvers:
                if self.approved_by is None:
                    self.approved_by = user
                    self.save(update_fields=("approved_by",))
                else:
                    raise AlreadyApprovedException(
                        f"DocumentBatch {self.pk} is already approved"
                    )
            else:
                raise CannotApproveException(
                    f"DocumentBatch {self.pk} cannot be approved "
                    f"by user {user.username}"
                )

    @property
    def generating(self) -> bool:
        try:
            return not self.fillbatchjob.complete
        except DocumentBatch.fillbatchjob.RelatedObjectDoesNotExist:
            return False

    @property
    def submitters(self) -> UserQuerySet:
        return User.objects.all().filter_permission(DocumentBatch, "submit")

    @property
    def approvers(self) -> UserQuerySet:
        return (
            User.objects.all()
            .filter_permission(DocumentBatch, "approve")
            .exclude(pk=self.creator_id)
        )

    @property
    def senders(self) -> UserQuerySet:
        return User.objects.all().filter_permission(DocumentBatch, "send")

    @property
    def sending(self) -> bool:
        return self.ebokssendjob_set.filter(complete=False).exists()

    @property
    def sent(self) -> bool:
        return self.ebokssendjob_set.filter(complete=True).exists()

    @property
    def flow(self):
        return {
            "generating": self.generating,
            "can_submit_for_approval": [user.pk for user in self.submitters],
            "can_revoke_submit_for_approval": (
                [self.submitted_by_id] if self.submitted_by_id else []
            ),
            "submitted_for_approval": self.submitted_by_id is not None,
            "can_approve": [user.pk for user in self.approvers],
            "can_revoke_approval": (
                [self.approved_by_id] if self.approved_by_id else []
            ),
            "approved": self.approved_by_id is not None,
            "can_send": [user.pk for user in self.senders],
            "sending": self.sending,
            "sent": self.sent,
        }

    def send_flow(self):
        async_to_sync(get_channel_layer().group_send)(
            f"batch_{self.pk}",
            {"type": "model.message", "flow": self.flow},
        )

    @property
    def first_created(self) -> datetime:
        return self.history.aggregate(min_date=Min("history_date"))["min_date"]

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
        verbose_name=_("Afsendelse"),
        null=False,
        blank=False,
        on_delete=models.CASCADE,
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
    error = models.BooleanField(default=False)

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
        if document_type == DocumentType.ADVANCE_TAX_REGISTRATION:
            return f"Forskudsopgørelse {year}"
        if document_type == DocumentType.INFORMATION_LETTER:
            return f"Informationsbrev {year}"
        if document_type == DocumentType.TAX_CARD:
            return f"Skattekort {year}"
        if document_type == DocumentType.TAX_RETURN:
            return f"Returopgørelse {year}"
        if document_type == DocumentType.SECONDARY_TAX_CARD:
            return f"Bikort {year}"
        if document_type == DocumentType.LANDING_TAX_CARD:
            return f"Indhandlingstrækkort {year}"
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
            id=self.recipient_id, year=self.tax_year, type=self.template.type
        )

        if hasattr(eskat_report, "registration_date") and (
            self.eskat_registration_date is None
            or eskat_report.registration_date > self.eskat_registration_date
        ):
            # Fetched data is newer
            should_rerender = True
            new_eskat_registration_date = eskat_report.registration_date

        # Always update context, even if eskat data is not newer,
        # because another data source may trigger a rendering,
        # and we need the eskat data for that
        contexts.append(eskat_report.to_dict())

        if should_rerender:
            # Query Datafordeler
            datafordeler_client: DafoClient = DafoClient.from_settings()
            dafo_item = datafordeler_client.fetch(id=self.recipient_id)
            contexts.append(dafo_item.to_dict())

        context = dict_merge(*contexts)
        context["generated_date"] = date.today()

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
            new_version = (
                Document.get_newest_version_number(
                    self.recipient_id,
                    self.tax_year,
                    template.id,
                )
                + 1
            )

            try:
                pdf_path: Path = pdf_mapping[self.recipient_id]
                new_document = Document.create(
                    self.batch,
                    None,
                    self.recipient_id,
                    self.tax_year,
                    new_eskat_registration_date,
                    pdf_path,
                    new_version,
                )
                return new_document, True
            finally:
                for file in pdf_out_dir.iterdir():
                    file.unlink()
                pdf_out_dir.rmdir()
        else:
            return self, False

    @staticmethod
    def get_newest_version_number(recipient_id, tax_year, template_id) -> int:
        return (
            Document.objects.filter(
                recipient_id=recipient_id,
                tax_year=tax_year,
                batch__template_id=template_id,
            ).aggregate(m=Max("version"))["m"]
            or 0
        )

    @staticmethod
    def create(
        batch: DocumentBatch | int,
        template: Template | int | None,
        recipient_id: str,
        tax_year: int,
        eskat_registration_date: datetime | None,
        file_path: Path,
        version: int | None,
        is_error: bool = False,
    ) -> "Document":

        if template is None:
            if type(batch) is int:
                batch = DocumentBatch.objects.get(pk=batch)
            batch = cast(DocumentBatch, batch)
            template = cast(Template, batch.template)

        batch_id: int = batch.id if type(batch) is DocumentBatch else cast(int, batch)
        template_id: int = (
            template.id if type(template) is Template else cast(int, template)
        )

        if version is None:
            version = (
                Document.get_newest_version_number(
                    recipient_id,
                    tax_year,
                    template_id,
                )
                + 1
            )

        new_document = Document(
            status=DocumentStatus.GENERATED,
            sent_time=None,
            version=version,
            tax_year=tax_year,
            recipient_id=recipient_id,
            eskat_registration_date=eskat_registration_date,
            batch_id=batch_id,
            error=is_error,
        )
        if is_error:
            new_document.set_errorfile(file_path)
        else:
            new_document.set_document(file_path)
        new_document.save()
        return new_document

    def send(self, client: EboksClient | None = None) -> "EboksMessage":
        # Send document to eboks, update status
        message: EboksMessage = EboksMessage.objects.create(document=self)
        self.save_status(DocumentStatus.SENDING)
        try:
            message.send(client)
        finally:
            self.update_from_eboksmessage(message)
        return message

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

    def set_document(self, pdf_path: Path):
        document_file_path = document_path(self, "unused")
        document_file_path_full = Path(settings.MEDIA_ROOT) / document_file_path
        os.makedirs(document_file_path_full.parent, exist_ok=True)
        shutil.copy(pdf_path, document_file_path_full)
        self.document.name = document_file_path

    def set_errorfile(self, file_path):
        document_file_path = document_path(self, "unused")
        document_file_path = (
            document_file_path[: document_file_path.rindex(".")] + ".txt"
        )
        document_file_path_full = Path(settings.MEDIA_ROOT) / document_file_path
        os.makedirs(document_file_path_full.parent, exist_ok=True)
        shutil.copy(file_path, document_file_path_full)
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

    def delete(self, *args, **kwargs):
        root = Path(settings.MEDIA_ROOT)
        files = set(
            [root / self.document.path]
            + [root / hist.document for hist in self.history.all()]
        )
        for file in files:
            if file.is_file():
                file.unlink()
        super().delete(*args, **kwargs)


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
        return self.document.batch.eboks_title or self.document.eboks_title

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
                raise EboksSendingFailed(str(e)) from e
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


class JobStatus(TextChoices):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class JobResult(DataclassWizard):
    job_result_data: Optional[Any] = None
    exception: Optional[Exception] = None
    completed_ids: List[str] = field(default_factory=list)
    failed_ids: List[str] = field(default_factory=list)


class ForsJob(models.Model):

    class Meta:
        abstract = True

    channel_layer = get_channel_layer()
    created = models.DateTimeField(
        auto_now_add=True,
    )
    updated = models.DateTimeField(
        auto_now=True,
    )

    @staticmethod
    def register_set_data(
        connection: Redis, set_key: str, job_types: Iterable[str], ids: Iterable[str]
    ):
        pipe = connection.pipeline()
        for id in ids:
            pipe.sadd(f"{set_key}:{JobStatus.PENDING}", id)
            for job_type in job_types:
                pipe.sadd(f"{set_key}:{job_type}:{JobStatus.PENDING}", id)
        pipe.execute()

    @staticmethod
    def clear_set(connection: Redis, set_key: str, suffixes: List[str]):
        pipe = connection.pipeline()
        for suffix in suffixes:
            pipe.delete(f"{set_key}:{suffix}")
        pipe.execute()

    @staticmethod
    def change_status(job, connection, job_class, result: JobResult):
        pipe = connection.pipeline()
        job_id = job.id
        set_key = job.meta["set_key"]
        batch_pk = job.meta["batch_pk"]
        job_pk = job.meta["job_pk"]
        job_type = job.meta["job_type"]
        in_total: bool = job.meta["in_total"]
        forward_return_value: bool = job.meta.get("forward_return_value", False)
        db_store_progress: bool = job.meta.get("db_store_progress", False)

        # Opdatér register med jobstatus ud fra det gennemførte job
        # Dette er en dict i redis, der mapper keys
        # (som identificerer en kombination af batch_id, jobstatus og jobtype)
        # til et set af recipient_ids
        # På denne måde kan vi se hvilke og hvor mange recipient_ids der
        # ligger i en given status (f.eks. kan dafo-pull have [1,2,3] i
        # completed og [4,5] i pending)
        old_status = JobStatus.PENDING
        for ids, new_status in (
            (result.completed_ids, JobStatus.COMPLETED),
            (result.failed_ids, JobStatus.FAILED),
        ):
            if len(ids) > 0:
                for id in ids:
                    if in_total:
                        pipe.smove(
                            f"{set_key}:{old_status}", f"{set_key}:{new_status}", id
                        )
                    pipe.smove(
                        f"{set_key}:{job_type}:{old_status}",
                        f"{set_key}:{job_type}:{new_status}",
                        id,
                    )
        pipe.execute()

        # Hent set-størrelser fra redis og læg i job_progress_count
        # Den er en dict der mapper batch/jobtype/status til antal jobs i kategorien
        # Dette gøres i en pipe for kun at have én round-trip til redis
        pipe = connection.pipeline()
        set_keys: List[str] = [
            f"{set_key}:{suffix}" for suffix in job_class.set_key_suffixes
        ]
        for key in set_keys:
            pipe.scard(key)
        pipe_responses = pipe.execute()
        job_progress_count: Dict[str, int] = {
            key: pipe_responses[i] for i, key in enumerate(set_keys)
        }

        data = {
            "type": "job.message",
            "id": job_id,
            "status": new_status,
            "progress": job_progress_count,
            **job.meta,
        }
        if forward_return_value:
            data["return_value"] = result.job_result_data
            data["completed_ids"] = result.completed_ids
            data["failed_ids"] = result.failed_ids

        assert ForsJob.channel_layer is not None
        try:
            async_to_sync(ForsJob.channel_layer.group_send)(f"batch_{batch_pk}", data)
        except Exception:  # pragma: no cover
            # Do not let an exception here trip up the rest of the code
            pass

        if db_store_progress:
            job_class.objects.filter(pk=job_pk).update(progress_data=job_progress_count)

    @property
    def set_key(self):
        raise NotImplementedError  # pragma: no cover

    set_key_suffixes: List[str | JobStatus] = [
        JobStatus.PENDING,
        JobStatus.COMPLETED,
        JobStatus.FAILED,
    ]

    @staticmethod
    def post_cleanup(
        set_key: str,
        connection_queue_name: str,
        job_class: "Type[ForsJob]",
    ) -> JobResult:
        connection = get_connection(connection_queue_name)
        ForsJob.clear_set(
            connection,
            set_key,
            job_class.set_key_suffixes,
        )
        return JobResult(completed_ids=["<all>"])

    def clear_redis(self, connection_queue_name: str):
        ForsJob.post_cleanup(
            self.set_key,
            connection_queue_name,
            self.__class__,
        )


class FillBatchJob(ForsJob):

    TYPE_ESKAT = "eskat"
    TYPE_DAFO = "dafo"
    TYPE_ODT = "odt"
    TYPE_PDF = "pdf"
    TYPE_CLEANUP = "create-cleanup"

    logger = logging.getLogger("FillBatchJob")

    batch = models.OneToOneField(
        DocumentBatch,
        null=False,
        on_delete=models.CASCADE,
    )

    tax_year = models.PositiveSmallIntegerField(
        null=False,
    )

    recipient_id_list = models.TextField(
        default="",
    )

    progress_data = models.JSONField(
        null=True,
    )

    complete = models.BooleanField(default=False)

    extra_context = models.JSONField(
        encoder=TaggedJSONEncoder,
        decoder=TaggedJSONDecoder,
        null=True,
    )

    @property
    def recipient_ids(self) -> List[str]:
        return self.recipient_id_list.split(",")

    @recipient_ids.setter
    def recipient_ids(self, ids: List[str]):
        for id in ids:
            if "," in id:
                raise ValueError("recipient_id may not contain comma")
        self.recipient_id_list = ",".join(ids)

    @property
    def template(self) -> Template:
        return self.batch.template

    @property
    def template_version(self) -> int:
        return self.batch.template_version

    @property
    def set_key(self):
        return f"rq:ctx:{self.batch.pk}"

    @property
    def job_prefix(self):
        return f"batch-create-{self.batch.pk}"

    @staticmethod
    def on_success(job: Job, connection, result: JobResult, *args, **kwargs):
        ForsJob.change_status(
            job,
            connection,
            FillBatchJob,
            result,
        )

    @cached_property
    def working_dir(self) -> Path:
        return Path("/tmp") / f"batch_{self.batch.pk}"

    @staticmethod
    def on_failure(
        job: Job, connection, exc_type, exc_value, traceback
    ):  # pragma: no cover
        print_tb(traceback)
        FillBatchJob.logger.exception(exc_value)

    @staticmethod
    def error_file(
        recipient_id: str,
        exception: Exception,
        work_dir: Path,
    ):
        output_file = work_dir / f"{recipient_id}.error"
        with output_file.open("a") as error_dump:
            TracebackException.from_exception(exception).print(file=error_dump)

    def run(
        self,
        fetch_queue_name: str = "fetch",
        odt_queue_name: str = "odt",
        pdf_queue_name: str = "pdf",
        monitor_queue_name: str = "monitor",
    ):
        redis_conn = get_connection(fetch_queue_name)
        working_dir = self.working_dir
        if not working_dir.exists():  # pragma: no branch
            working_dir.mkdir()

        self.register_set_data(
            redis_conn,
            self.set_key,
            (self.TYPE_ESKAT, self.TYPE_DAFO, self.TYPE_ODT, self.TYPE_PDF),
            self.recipient_ids,
        )
        self.register_set_data(
            redis_conn, self.set_key, (self.TYPE_CLEANUP,), ("<all>",)
        )

        # Read template file, and store unzipped data in redis
        odt_data = ODTUtil.load_to_memory(
            self.template.full_path(self.template_version)
        )
        odt_key = f"shared:odt:{uuid4().hex}"
        redis_conn.set(odt_key, pickle.dumps(odt_data), ex=10 * 60 * 60)

        odt_job_chunk: Dict[str, str] = {}

        # Map pdf job ids to lists of recipients
        pdf_jobs: Dict[str, List[str]] = {}

        odt_queue = django_rq.get_queue(odt_queue_name)
        pdf_queue = django_rq.get_queue(pdf_queue_name)
        monitor_queue = django_rq.get_queue(monitor_queue_name)

        counters: Dict[str, int] = defaultdict(lambda: 0)
        for recipient_id in self.recipient_ids:

            kwargs = {
                "batch_pk": self.batch.pk,
                "template_pk": self.template.pk,
                "recipient_id": recipient_id,
                "tax_year": self.tax_year,
                "document_type": self.batch.template.type,
                "work_dir": self.working_dir,
                "redis_odt_key": odt_key,
                "set_key": self.set_key,
                "connection_queue_name": fetch_queue_name,
                "extra_context": self.extra_context,
            }

            """
            counters[self.TYPE_ESKAT] += 1
            eskat_job = fetch_queue.enqueue_job(
                fetch_queue.create_job(
                    func=FillBatchJob.get_eskat_info,
                    job_id=f"{self.job_prefix}-eskat-{counters[self.TYPE_ESKAT]}",
                    on_success=FillBatchJob.on_success,
                    on_failure=FillBatchJob.on_failure,
                    retry=retry,
                    result_ttl=3600,
                    meta={
                        "set_key": self.set_key,
                        "job_type": FillBatchJob.TYPE_ESKAT,
                        "batch_pk": self.batch.pk,
                        "job_pk": self.pk,
                        "items": [recipient_id],
                        "in_total": True,
                    },
                    kwargs=kwargs,
                )
            )

            counters[self.TYPE_DAFO] += 1
            dafo_job = fetch_queue.enqueue_job(
                fetch_queue.create_job(
                    func=FillBatchJob.get_dafo_info,
                    job_id=f"{self.job_prefix}-dafo-{counters[self.TYPE_DAFO]}",
                    on_success=FillBatchJob.on_success,
                    on_failure=FillBatchJob.on_failure,
                    retry=retry,
                    result_ttl=3600,
                    meta={
                        "set_key": self.set_key,
                        "job_type": FillBatchJob.TYPE_DAFO,
                        "batch_pk": self.batch.pk,
                        "job_pk": self.pk,
                        "items": [recipient_id],
                        "in_total": True,
                    },
                    kwargs=kwargs,
                )
            )"""

            counters[self.TYPE_ODT] += 1
            odt_job = odt_queue.enqueue_job(
                odt_queue.create_job(
                    func=FillBatchJob.render_odt,
                    job_id=f"{self.job_prefix}-odt-{counters[self.TYPE_ODT]}",
                    # depends_on=Dependency(
                    #     jobs=[eskat_job.id, dafo_job.id], allow_failure=True
                    # ),
                    on_success=FillBatchJob.on_success,
                    on_failure=FillBatchJob.on_failure,
                    result_ttl=3600,
                    meta={
                        "set_key": self.set_key,
                        "job_type": FillBatchJob.TYPE_ODT,
                        "batch_pk": self.batch.pk,
                        "job_pk": self.pk,
                        "items": [recipient_id],
                        "in_total": True,
                    },
                    kwargs=kwargs,
                )
            )
            odt_job_chunk[recipient_id] = odt_job.id

            if len(odt_job_chunk) >= 10:
                # Run only one pdf job for every ~10 odts, because conversion
                # is faster in batches (involves system call to libreoffice)
                counters[self.TYPE_PDF] += 1

                pdf_job = pdf_queue.enqueue_job(
                    pdf_queue.create_job(
                        func=FillBatchJob.render_pdf_chunk,
                        job_id=f"{self.job_prefix}-pdf-{counters[self.TYPE_PDF]}",
                        depends_on=Dependency(
                            jobs=list(odt_job_chunk.values()), allow_failure=True
                        ),
                        on_success=FillBatchJob.on_success,
                        on_failure=FillBatchJob.on_failure,
                        result_ttl=3600,
                        meta={
                            "set_key": self.set_key,
                            "job_type": FillBatchJob.TYPE_PDF,
                            "batch_pk": self.batch.pk,
                            "job_pk": self.pk,
                            "items": list(odt_job_chunk.keys()),
                            "in_total": True,
                            # includes return value from FillBatchJob.render_pdf
                            # in response to websocket
                            "forward_return_value": True,
                        },
                        kwargs=kwargs,
                    )
                )
                odt_job_chunk = {}
                pdf_jobs[pdf_job.id] = list(odt_job_chunk.keys())
        kwargs = {
            "batch_pk": self.batch.pk,
            "template_pk": self.template.pk,
            "recipient_id": None,
            "tax_year": self.tax_year,
            "document_type": self.batch.template.type,
            "work_dir": self.working_dir,
            "redis_odt_key": odt_key,
            "set_key": self.set_key,
            "connection_queue_name": fetch_queue_name,
        }

        if len(odt_job_chunk) > 0:
            counters[self.TYPE_PDF] += 1

            pdf_job = pdf_queue.enqueue_job(
                pdf_queue.create_job(
                    func=FillBatchJob.render_pdf_chunk,
                    job_id=f"{self.job_prefix}-pdf-{counters[self.TYPE_PDF]}",
                    depends_on=Dependency(
                        jobs=list(odt_job_chunk.values()), allow_failure=True
                    ),
                    on_success=FillBatchJob.on_success,
                    on_failure=FillBatchJob.on_failure,
                    result_ttl=3600,
                    meta={
                        "set_key": self.set_key,
                        "job_type": FillBatchJob.TYPE_PDF,
                        "batch_pk": self.batch.pk,
                        "job_pk": self.pk,
                        "items": list(odt_job_chunk.keys()),
                        "in_total": True,
                        # includes return value from FillBatchJob.render_pdf
                        # in response to websocket
                        "forward_return_value": True,
                    },
                    kwargs=kwargs,
                )
            )
            pdf_jobs[pdf_job.id] = list(odt_job_chunk.keys())

        pdf_key = f"shared:pdf:{self.pk}"
        redis_conn.set(pdf_key, pickle.dumps(pdf_jobs), ex=10 * 60 * 60)

        monitor_job = monitor_queue.enqueue_job(
            monitor_queue.create_job(
                func=FillBatchJob.monitor_pdf,
                job_id=f"{self.job_prefix}-monitor",
                result_ttl=3600,
                timeout=48 * 60 * 60,
                meta={
                    "set_key": self.set_key,
                    "job_type": FillBatchJob.TYPE_PDF,
                    "batch_pk": self.batch.pk,
                    "job_pk": self.pk,
                    "items": [],
                    "in_total": True,
                    # includes return value from FillBatchJob.render_pdf
                    # in response to websocket
                    "forward_return_value": True,
                },
                kwargs={
                    "batch_pk": self.batch.pk,
                    "template_pk": self.template.pk,
                    "tax_year": self.tax_year,
                    "work_dir": working_dir,
                    "expected_count": len(self.recipient_ids),
                    "connection_queue_name": fetch_queue_name,
                },
            )
        )

        cleanup_job = monitor_queue.enqueue_job(
            monitor_queue.create_job(
                func=FillBatchJob.cleanup,
                job_id=f"{self.job_prefix}-cleanup",
                # Run even when dependent jobs have failed
                depends_on=Dependency(
                    jobs=list(pdf_jobs.keys()) + [monitor_job.id], allow_failure=True
                ),
                on_success=FillBatchJob.on_success,
                on_failure=FillBatchJob.on_failure,
                meta={
                    "set_key": self.set_key,
                    "job_type": FillBatchJob.TYPE_CLEANUP,
                    "batch_pk": self.batch.pk,
                    "job_pk": self.pk,
                    "items": ["<all>"],
                    "in_total": False,
                    "db_store_progress": True,
                },
                kwargs=kwargs,
            )
        )

        # Opryd redis-data om jobstatus
        monitor_queue.enqueue_job(
            monitor_queue.create_job(
                func=FillBatchJob.post_cleanup_job,
                job_id=f"{self.job_prefix}-post-cleanup-{uuid4().hex}",
                depends_on=Dependency(jobs=[cleanup_job.id], allow_failure=True),
                # Ingen on_success; den ville lægge flere data i redis
                kwargs={
                    "set_key": self.set_key,
                    "connection_queue_name": fetch_queue_name,
                },
            )
        )
        # Do not register

        # TODO: Gem relevant data i DB.
        #  Det er data som vi vil vise i UI hvis man kommer ind dagen efter
        # * Er det relevant at gemme fejlbeskeder, jobstatus, antal gennemførte osv?

    @staticmethod
    def check_has_run(connection: Redis):  # pragma: no cover
        if not settings.TESTING:  # type: ignore[misc]
            current: Job | None = get_current_job()
            if current is not None:
                if connection.sismember(
                    f"{current.meta['set_key']}:{current.meta['job_type']}:completed",
                    current.id,
                ):
                    print(f"JOB {current.id} HAS ALREADY COMPLETED")

    @staticmethod
    def get_eskat_info(
        batch_pk: int,
        template_pk: int,
        recipient_id: str,
        tax_year: int,
        document_type: str,
        work_dir: Path | None = None,
        connection_queue_name: str = "default",
        **kwargs,
    ) -> JobResult:
        data = None
        latest_exception: Exception | None = None

        connection: Redis = get_connection(connection_queue_name)
        FillBatchJob.check_has_run(connection)
        limiter = SyncSemaphore(
            name="eskat",
            capacity=2,
            max_sleep=36000,
            expiry=36000,
            connection=connection,
        )

        with EskatClient.from_settings() as eskat_client:
            retries = 10
            while retries > 0:  # pragma: no branch
                with limiter:
                    try:
                        data = eskat_client.fetch(
                            id=recipient_id,
                            year=tax_year,
                            type=DocumentType(document_type),
                        ).to_dict()
                        if work_dir is not None:  # pragma: no cover
                            out_file = work_dir / f"{recipient_id}.eskat"
                            out_file.write_bytes(pickle.dumps(data))
                        latest_exception = None
                        break
                    except NotFoundException as e:  # pragma: no cover
                        latest_exception = e
                        break
                    except Exception as e:  # pragma: no cover
                        latest_exception = e
                        retries -= 1
        if latest_exception is not None:
            # Normally we would catch and log exception here,
            # but we run this inside the odt job, which does that for us
            raise latest_exception
        return JobResult(job_result_data=data, completed_ids=[recipient_id])

    @staticmethod
    def get_dafo_info(
        recipient_id: str,
        work_dir: Path | None = None,
        connection_queue_name: str = "default",
        **kwargs,
    ) -> JobResult:
        connection: Redis = get_connection(connection_queue_name)
        FillBatchJob.check_has_run(connection)
        with DafoClient.from_settings() as dafo_client:
            # Normally we would catch and log exception here,
            # but we run this inside the odt job, which does that for us
            data = dafo_client.fetch(id=recipient_id).to_dict()
            if work_dir is not None:  # pragma: no cover
                out_file = work_dir / f"{recipient_id}.dafo"
                out_file.write_bytes(pickle.dumps(data))
        return JobResult(job_result_data=data, completed_ids=[recipient_id])

    @staticmethod
    def render_odt(
        batch_pk: int,
        template_pk: int,
        recipient_id: str,
        tax_year: int,
        redis_odt_key,
        work_dir: Path,
        document_type: str,
        connection_queue_name: str = "default",
        **kwargs,
    ) -> JobResult:
        try:
            connection: Redis = get_connection(connection_queue_name)
            FillBatchJob.check_has_run(connection)
            current: Job | None = get_current_job()
            assert current is not None

            try:
                FillBatchJob.get_dafo_info(
                    recipient_id, work_dir, connection_queue_name
                )
            except Exception:
                # Selv hvis vi ikke kan tilgå dafo, skal det ikke stoppe os
                pass
            FillBatchJob.get_eskat_info(
                batch_pk,
                template_pk,
                recipient_id,
                tax_year,
                document_type,
                work_dir,
                connection_queue_name,
            )

            contexts = {}

            eskat_file = work_dir / f"{recipient_id}.eskat"
            if eskat_file.is_file():
                contexts[FillBatchJob.TYPE_ESKAT] = pickle.loads(
                    eskat_file.read_bytes()
                )
            else:
                return JobResult(
                    exception=InputDataMissingException(
                        f"Missing input data from "
                        f"{FillBatchJob.TYPE_ESKAT} in ODT rendering"
                    ),
                    failed_ids=[recipient_id],
                )

            dafo_file = work_dir / f"{recipient_id}.dafo"
            if dafo_file.is_file():
                contexts[FillBatchJob.TYPE_DAFO] = pickle.loads(dafo_file.read_bytes())

            context = dict_merge(
                contexts.get(FillBatchJob.TYPE_DAFO, {}),
                contexts[FillBatchJob.TYPE_ESKAT],
            )
            context["generated_date"] = date.today()
            extra_context = kwargs.get("extra_context")
            if extra_context:
                context.update(extra_context)
            registration_date = context.get("registration_date")
            odt_raw = connection.get(redis_odt_key)
            assert type(odt_raw) is bytes
            odt_data: List[Tuple[zipfile.ZipInfo, bytes]] = pickle.loads(odt_raw)
            out_filename: Path = work_dir / f"{recipient_id}.odt"
            ODTUtil.render_single(odt_data, context, out_filename)
            return JobResult(
                job_result_data={
                    "recipient_id": recipient_id,
                    "out_filename": out_filename,
                    "registration_date": registration_date,
                },
                completed_ids=[recipient_id],
            )
        except Exception as e:  # pragma: no cover
            FillBatchJob.error_file(recipient_id, e, work_dir)
            return JobResult(
                exception=e,
                failed_ids=[recipient_id],
            )

    @staticmethod
    def render_pdf_chunk(
        batch_pk: int, template_pk: int, tax_year: int, work_dir: Path, **kwargs
    ):
        current: Job | None = get_current_job()
        assert current is not None

        completed_ids = []
        failed_ids = set()

        odt_paths: Dict[str, Path] = {}
        registration_dates: Dict[str, datetime] = {}
        exception: MessageException
        for recipient_id in current.meta["items"]:
            odt_path = work_dir / f"{recipient_id}.odt"
            if odt_path.is_file():
                odt_paths[recipient_id] = odt_path
            else:
                exception = InputDataMissingException(
                    f"Missing ODT file for PDF rendering {recipient_id}"
                )
                FillBatchJob.error_file(recipient_id, exception, work_dir)
                failed_ids.add(recipient_id)

            eskat_path = work_dir / f"{recipient_id}.eskat"
            if eskat_path.is_file():
                eskat_data = pickle.loads(eskat_path.read_bytes())
                registration_dates[recipient_id] = eskat_data["registration_date"]

        runs = 5
        document_pk_map: Dict[str, int] = {}
        while len(odt_paths) > 0 and runs > 0:
            runs -= 1
            pdf_dir, pdf_path_map = ODTUtil.to_pdf(odt_paths, work_dir)
            for recipient_id in odt_paths.keys():
                pdf_path: Path = pdf_path_map[recipient_id]
                if pdf_path.exists():
                    # monitor_pdf will pick up the generated pdf file
                    # and create a Document

                    try:
                        new_document = Document.objects.get(
                            batch_id=batch_pk, recipient_id=recipient_id, error=False
                        )
                    except Document.DoesNotExist:
                        # In the rare event that monitorjob does not create a document,
                        # create one here as a fallback.
                        new_document = Document.create(
                            batch=batch_pk,
                            template=template_pk,
                            recipient_id=recipient_id,
                            tax_year=tax_year,
                            eskat_registration_date=registration_dates[recipient_id],
                            file_path=pdf_path,
                            version=None,
                        )
                    document_pk_map[recipient_id] = new_document.pk

                    completed_ids.append(recipient_id)
                else:
                    print(f"pdf path {pdf_path} does not exist")
            for id in completed_ids:
                if id in odt_paths:  # pragma: no branch
                    print(f"found pdf for {id}, removing from list")
                    del odt_paths[id]

        for recipient_id in odt_paths.keys():
            print(f"{recipient_id} remains in list")
            # We tried 5 times and still no pdf
            exception = PdfRenderFailedException(
                f"Failed to render PDF for recipient id {recipient_id}"
            )
            FillBatchJob.error_file(recipient_id, exception, work_dir)
            failed_ids.add(recipient_id)

        return JobResult(
            job_result_data=document_pk_map,
            completed_ids=[],  # completed_ids,
            failed_ids=list(failed_ids),
        )

    @staticmethod
    def monitor_pdf(
        batch_pk: int,
        template_pk: int,
        tax_year: int,
        work_dir: Path,
        expected_count: int,
        connection_queue_name: str = "default",
    ):
        try:
            connection: Redis = get_connection(connection_queue_name)
            current: Job | None = get_current_job()
            assert current is not None
            observer = Observer()

            def callback(file_path_raw: str, count: int):
                try:
                    file_path = Path(file_path_raw)

                    if count >= expected_count:
                        FillBatchJob.logger.info(
                            f"monitor_pdf saw {count} files "
                            f"(expected {expected_count}). Stopping."
                        )
                        observer.stop()
                    recipient_id: str = file_path.stem

                    eskat_file = work_dir / f"{recipient_id}.eskat"
                    if eskat_file.is_file():
                        eskat_data = pickle.loads(eskat_file.read_bytes())
                        registration_date = eskat_data["registration_date"]
                    else:
                        registration_date = None

                    is_error = file_path.suffix == ".error"

                    try:
                        document: Document = Document.objects.get(
                            batch=batch_pk,
                            recipient_id=recipient_id,
                            tax_year=tax_year,
                        )
                        document.set_document(file_path)
                        document.eskat_registration_date = registration_date
                        document.save(
                            update_fields=("document", "eskat_registration_date")
                        )
                    except Document.DoesNotExist:
                        document = Document.create(
                            batch=batch_pk,
                            template=template_pk,
                            recipient_id=recipient_id,
                            tax_year=tax_year,
                            eskat_registration_date=registration_date,
                            file_path=file_path,
                            version=None,
                            is_error=is_error,
                        )
                    except MultipleObjectsReturned:  # pragma: no cover
                        qs = Document.objects.filter(
                            batch=batch_pk,
                            recipient_id=recipient_id,
                            tax_year=tax_year,
                        ).order_by("pk")
                        document = qs[0]
                        document.set_document(file_path)
                        document.eskat_registration_date = registration_date
                        document.save(
                            update_fields=("document", "eskat_registration_date")
                        )
                        for d in qs[1:]:
                            d.delete()

                    ForsJob.change_status(
                        current,
                        connection,
                        FillBatchJob,
                        JobResult(
                            job_result_data={recipient_id: document.pk},
                            completed_ids=[recipient_id] if not is_error else [],
                            failed_ids=[recipient_id] if is_error else [],
                        ),
                    )
                    document_count: int = (
                        Document.objects.filter(batch_id=batch_pk)
                        .distinct("recipient_id")
                        .count()
                    )
                    if document_count >= expected_count:
                        FillBatchJob.logger.info(
                            f"monitor_pdf saw {document_count} documents "
                            f"(expected {expected_count}). Stopping."
                        )
                        observer.stop()
                except Exception as e:  # pragma: no cover
                    FillBatchJob.logger.exception(e)
                    pass

            counter = RunningFileCounter([".pdf", ".error"], 1, callback)
            observer.schedule(
                counter,
                str(work_dir),
                recursive=False,
            )

            FillBatchJob.logger.info(
                f"monitor_pdf started, waiting for {expected_count} files"
            )

            # Must start observer before tallying existing files,
            # to ensure we catch them all
            observer.start()

            for file in work_dir.iterdir():
                if file.suffix in (".pdf", ".error"):
                    counter.on_closed(FileClosedEvent(src_path=str(file)))

            observer.join()
            FillBatchJob.logger.info("monitor_pdf joined callback")
        except Exception as e:  # pragma: no cover
            FillBatchJob.logger.exception(e)
            raise
        finally:
            FillBatchJob.logger.info("monitor_pdf ended")

    @staticmethod
    def cleanup(
        batch_pk: int,
        work_dir: Path,
        redis_odt_key: str | None,
        connection_queue_name: str = "default",
        **kwargs,
    ) -> JobResult:
        if str(work_dir.parent) == tempfile.gettempdir():
            for root, dirs, files in work_dir.walk(top_down=False):
                for name in files:
                    (root / name).unlink()
                for name in dirs:
                    (root / name).rmdir()
            work_dir.rmdir()
        if redis_odt_key is not None:
            redis_conn = get_connection(connection_queue_name)
            redis_conn.delete(redis_odt_key)
        FillBatchJob.objects.filter(batch_id=batch_pk).update(complete=True)
        DocumentBatch.objects.get(pk=batch_pk).send_flow()
        return JobResult(completed_ids=["<all>"])

    @staticmethod
    def post_cleanup_job(
        set_key: str, connection_queue_name: str = "default"
    ) -> JobResult:  # type: ignore[override]
        return ForsJob.post_cleanup(set_key, connection_queue_name, FillBatchJob)


FillBatchJob.set_key_suffixes = [str(x) for x in ForsJob.set_key_suffixes] + [
    f"{job_type}:{status}"
    for status in (JobStatus.PENDING, JobStatus.COMPLETED, JobStatus.FAILED)
    for job_type in (
        FillBatchJob.TYPE_ESKAT,
        FillBatchJob.TYPE_DAFO,
        FillBatchJob.TYPE_ODT,
        FillBatchJob.TYPE_PDF,
        FillBatchJob.TYPE_CLEANUP,
    )
]


class EboksSendJob(ForsJob):

    logger = logging.getLogger("EboksSendJob")

    TYPE_EBOKS = "eboks"
    TYPE_CLEANUP = "eboks-cleanup"

    batch = models.ForeignKey(
        DocumentBatch,
        null=False,
        on_delete=models.CASCADE,
    )

    creation_job = models.ForeignKey(
        FillBatchJob,
        null=True,
        on_delete=models.SET_NULL,
    )

    recipient_id_list = models.TextField(
        default="",
    )

    progress_data = models.JSONField(
        null=True,
    )

    complete = models.BooleanField(default=False)

    @property
    def job_prefix(self):
        return f"batch-eboks-{self.batch.pk}"

    @property
    def set_key(self):
        return f"rq:ctx:{self.batch.pk}"

    @property
    def recipient_ids(self) -> List[str]:
        return self.recipient_id_list.split(",")

    @recipient_ids.setter
    def recipient_ids(self, ids: List[str]):
        for id in ids:
            if "," in id:
                raise ValueError("recipient_id may not contain comma")
        self.recipient_id_list = ",".join(ids)

    @staticmethod
    def on_success(job: Job, connection, result: JobResult, *args, **kwargs):
        ForsJob.change_status(
            job,
            connection,
            EboksSendJob,
            result,
        )

    @staticmethod
    def on_failure(job: Job, connection, exc_type, exc_value, traceback):
        EboksSendJob.logger.exception(exc_value)

    def run(self, eboks_queue_name: str = "eboks"):
        redis_conn = get_connection(eboks_queue_name)

        jobs: List[Job] = []
        queue = django_rq.get_queue(eboks_queue_name)

        pdf_jobs: Dict[str, str] = {}
        if self.creation_job is not None and not self.creation_job.complete:
            pdf_key = f"shared:pdf:{self.creation_job.pk}"
            pdf_jobs_data: bytes = cast(bytes, redis_conn.get(pdf_key))
            pdf_jobs_raw = pickle.loads(pdf_jobs_data)
            pdf_jobs = {
                recipient_id: job_id
                for job_id, recipient_ids in pdf_jobs_raw.items()
                for recipient_id in recipient_ids
            }

        self.register_set_data(
            redis_conn, self.set_key, (self.TYPE_EBOKS,), self.recipient_ids
        )
        counters: Dict[str, int] = defaultdict(lambda: 0)

        for recipient_id in self.recipient_ids:
            counters[self.TYPE_EBOKS] += 1
            eboks_job = queue.enqueue_job(
                queue.create_job(
                    func=EboksSendJob.send_eboks,
                    job_id=f"{self.job_prefix}-eboks-{counters[self.TYPE_EBOKS]}",
                    on_success=EboksSendJob.on_success,
                    on_failure=EboksSendJob.on_failure,
                    depends_on=(
                        None
                        if self.creation_job is None or self.creation_job.complete
                        else [pdf_jobs[recipient_id]]
                    ),
                    meta={
                        "set_key": self.set_key,
                        "job_type": self.TYPE_EBOKS,
                        "batch_pk": self.batch.pk,
                        "job_pk": self.pk,
                        "items": [recipient_id],
                        "in_total": True,
                        "forward_return_value": True,
                    },
                    kwargs={
                        "batch_pk": self.batch_id,
                        "recipient_id": recipient_id,
                    },
                )
            )
            jobs.append(eboks_job)

        jobs.append(
            queue.enqueue_job(
                queue.create_job(
                    func=EboksSendJob.cleanup,
                    job_id=f"{self.job_prefix}-cleanup",
                    on_success=EboksSendJob.on_success,
                    on_failure=EboksSendJob.on_failure,
                    depends_on=[job.id for job in jobs],
                    meta={
                        "set_key": self.set_key,
                        "job_type": self.TYPE_CLEANUP,
                        "batch_pk": self.batch.pk,
                        "job_pk": self.pk,
                        "in_total": True,
                    },
                    kwargs={
                        "batch_pk": self.batch.pk,
                        "job_pk": self.pk,
                    },
                )
            )
        )

    @staticmethod
    def send_eboks(batch_pk: int, recipient_id: str) -> JobResult:
        current: Job | None = get_current_job()
        assert current is not None
        for dependency in current.fetch_dependencies():
            if dependency is not None:  # pragma: no branch
                dependency_result: JobResult = cast(
                    JobResult, dependency.return_value()
                )
                if (
                    dependency_result is None
                    or dependency_result.job_result_data is None
                ):  # pragma: no branch
                    return JobResult(
                        exception=InputDataMissingException(
                            f"Missing input data from "
                            f"{dependency.meta['job_type']} in Eboks dispatch"
                        ),
                        failed_ids=[recipient_id],
                    )
        with EboksClient.from_settings() as client:
            document: Document | None = Document.objects.filter(
                batch_id=batch_pk, recipient_id=recipient_id, error=False
            ).first()
            if document is None:
                return JobResult(
                    failed_ids=[recipient_id],
                    job_result_data={},
                )
            else:
                message: EboksMessage = document.send(client)
                return JobResult(
                    completed_ids=[recipient_id],
                    job_result_data={"message_id": message.message_id},
                )

    @staticmethod
    def cleanup(batch_pk: int, job_pk: int) -> JobResult:
        EboksSendJob.objects.filter(pk=job_pk).update(complete=True)
        DocumentBatch.objects.get(pk=batch_pk).send_flow()
        return JobResult(completed_ids=["<all>"])


EboksSendJob.set_key_suffixes = [str(x) for x in ForsJob.set_key_suffixes] + [
    f"{job_type}:{status}"
    for status in (JobStatus.PENDING, JobStatus.COMPLETED, JobStatus.FAILED)
    for job_type in (EboksSendJob.TYPE_EBOKS,)
]

"""
Vi kommer nok til at anvende det her til lidt omskrivning

import itertools
import pickle
from pathlib import *
from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.models import *
from forsendelsesportal.odt import *
from concurrent.futures.thread import ThreadPoolExecutor
import subprocess


def decimal_serializer(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, datetime):
    if isinstance(obj, datetime):
        return obj.isoformat()
    raise TypeError("Type not serializable")


eskatclient = EskatClient.from_settings()
dafoclient = DafoClient.from_settings()
odt_data = ODTUtil.load_to_memory(
    Template.objects.get(type=DocumentType.ADVANCE_TAX_REGISTRATION).full_path()
)

from forsendelsesportal.exceptions import *


def run_for_cpr(cpr):
    eskat_data = eskatclient.get_advance_tax_registration(2027, cpr).to_dict()
    dafo_data = {}
    try:
        dafo_data = dafoclient.get_person(cpr).to_dict()
    except NotFoundException:
        pass
    ep = Path("/tmp") / "odt" / f"{cpr}.eskat"
    dp = Path("/tmp") / "odt" / f"{cpr}.dafo"
    ep.write_bytes(pickle.dumps(eskat_data))
    dp.write_bytes(pickle.dumps(dafo_data))
    data = dict_merge(dafo_data, eskat_data)
    odt_filename: Path = Path("/tmp") / "odt" / f"{cpr}.odt"
    ODTUtil.render_single(odt_data, data, odt_filename)


with ThreadPoolExecutor(max_workers=2) as executor:
    with open("/tmp/cprs.csv", "r") as fp:
        futures = []
        for line in fp.readlines():
            l = line.strip()
            if Path(f"/tmp/odt/{l}.odt").exists():
                continue
            future = executor.submit(run_for_cpr, l)
            futures.append(future)
        for future in futures:
            future.result()


p = Path("/tmp") / "odt"
odt_files = []
pdf_files = set()
for file in p.iterdir():
    if file.suffix == ".odt":
        odt_files.append(file.name)
    if file.suffix == ".pdf":
        pdf_files.add(file.name)


odt_files = [
    f
    for f in odt_files
    if not (Path("/tmp/odt") / (Path(f).stem + ".pdf")).exists()
]
print(len(odt_files))

for chunk in itertools.batched(odt_files, 100):
    retries = 5
    while retries > 0:  # pragma: no branch
        retries -= 1
        process = subprocess.run(
            [
                "libreoffice",
                "--headless",
                "--convert-to",
                f"pdf:writer_pdf_Export:{ODTUtil.pdf_spec}",
                "--outdir",
                "/tmp/odt",
                *[f"/tmp/odt/{f}" for f in chunk],
                "2>&1",
            ],
        )
        if process.returncode == 0:  # pragma: no branch
            break
"""
