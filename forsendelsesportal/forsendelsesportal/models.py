import logging
import os
import pickle
import shutil
import tempfile
import zipfile
from collections import defaultdict
from dataclasses import field
from datetime import datetime
from functools import cached_property
from hashlib import sha256
from pathlib import Path, PurePath
from time import sleep
from traceback import print_tb
from typing import Any, Dict, List, Optional, Set, Tuple, Type, cast
from uuid import uuid4

import django_rq
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from dataclass_wizard import DataclassWizard
from django.conf import settings
from django.core.files.base import File
from django.db import models
from django.db.models import Max, QuerySet
from django.db.models.enums import TextChoices
from django.utils.translation import gettext_lazy as _
from django_rq import get_connection
from redis import Redis
from rq import Queue
from rq.job import Dependency, Job, Retry, get_current_job
from simple_history.models import HistoricalRecords

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eboks import (
    EboksClient,
    EboksMessageType,
    MessageFailureException,
)
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.exceptions import (
    InputDataMissingException,
    NotFoundException,
)
from forsendelsesportal.odt import ODTUtil
from forsendelsesportal.util import dict_merge


class DocumentType(models.TextChoices):
    FINAL_SETTLEMENT = "FS", _("Årsopgørelse")
    TAX_CARD = "TC", _("Skattekort - F4")
    INFORMATION_LETTER = "IL", _("Informationsbrev")
    ADVANCE_TAX_REGISTRATION = "AR", _("Forskudsskema - F1")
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

            try:
                pdf_path: Path = pdf_mapping[self.recipient_id]
                new_document = Document.create(
                    self.batch,
                    None,
                    self.recipient_id,
                    self.tax_year,
                    new_eskat_registration_date,
                    pdf_path,
                    self.version + 1,
                )
                return new_document, True
            finally:
                for file in pdf_out_dir.iterdir():
                    file.unlink()
                pdf_out_dir.rmdir()
        else:
            return self, False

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
            newest_version = Document.objects.filter(
                recipient_id=recipient_id,
                tax_year=tax_year,
                batch__template_id=template_id,
            ).aggregate(m=Max("version"))["m"]
            if newest_version is None:
                newest_version = 0
            version = newest_version + 1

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
        shutil.move(file_path, document_file_path_full)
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
    queue: Queue = django_rq.get_queue("default")
    created = models.DateTimeField(
        auto_now_add=True,
    )
    updated = models.DateTimeField(
        auto_now=True,
    )

    @staticmethod
    def register_job(job: Job):
        set_key: str = job.meta["set_key"]
        items: List[str] = job.meta["items"]
        job_type: str = job.meta["job_type"]
        in_total: bool = job.meta["in_total"]
        pipe = ForsJob.queue.connection.pipeline()
        for item in items:
            if in_total:
                pipe.sadd(f"{set_key}:{JobStatus.PENDING}", item)
            if job_type is not None:  # pragma: no branch
                pipe.sadd(f"{set_key}:{job_type}:{JobStatus.PENDING}", item)
        pipe.execute()

    @staticmethod
    def clear_set(set_key: str, suffixes: List[str]):
        pipe = ForsJob.queue.connection.pipeline()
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
        async_to_sync(ForsJob.channel_layer.group_send)(f"batch_{batch_pk}", data)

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
    def post_cleanup(job_class, set_key: str):
        ForsJob.clear_set(
            set_key,
            job_class.set_key_suffixes,
        )
        return JobResult(completed_ids=["<all>"])

    def clear_redis(self):
        ForsJob.post_cleanup(self.__class__, self.set_key)


class FillBatchJob(ForsJob):

    TYPE_ESKAT = "eskat"
    TYPE_DAFO = "dafo"
    TYPE_ODT = "odt"
    TYPE_PDF = "pdf"
    TYPE_CLEANUP = "cleanup"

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
    def on_failure(job: Job, connection, exc_type, exc_value, traceback):
        print(f"JOB {job.id} FAILED WITH EXCEPTION: {exc_value}")
        print_tb(traceback)
        FillBatchJob.logger.exception(exc_value)

    def run(self):
        redis_conn = get_connection("default")
        working_dir = self.working_dir
        if not working_dir.exists():  # pragma: no branch
            working_dir.mkdir()

        # Read template file, and store unzipped data in redis
        odt_data = ODTUtil.load_to_memory(
            self.template.full_path(self.template_version)
        )
        odt_key = f"shared:odt:{uuid4().hex}"
        redis_conn.set(odt_key, pickle.dumps(odt_data), ex=10 * 60 * 60)

        odt_job_chunk: Dict[str, str] = {}

        # Map pdf job ids to lists of recipients
        pdf_jobs: Dict[str, List[str]] = {}
        jobs = []
        queue = ForsJob.queue
        retry = Retry(5, 2)

        counters = defaultdict(lambda: 0)

        for recipient_id in self.recipient_ids:

            counters[FillBatchJob.TYPE_ESKAT] += 1
            eskat_job = queue.enqueue(
                f=FillBatchJob.get_eskat_info,
                job_id=f"{self.job_prefix}-eskat-{counters[FillBatchJob.TYPE_ESKAT]}",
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
                kwargs={
                    "recipient_id": recipient_id,
                    "year": self.tax_year,
                    "document_type": self.batch.template.type,
                    "out_dir": working_dir,
                },
            )
            jobs.append(eskat_job)
            self.register_job(eskat_job)

            counters[FillBatchJob.TYPE_DAFO] += 1
            dafo_job = queue.enqueue(
                f=FillBatchJob.get_dafo_info,
                job_id=f"{self.job_prefix}-dafo-{counters[FillBatchJob.TYPE_DAFO]}",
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
                kwargs={
                    "recipient_id": recipient_id,
                    "out_dir": working_dir,
                },
            )
            jobs.append(dafo_job)
            self.register_job(dafo_job)

            counters[FillBatchJob.TYPE_ODT] += 1
            odt_job = queue.enqueue(
                f=FillBatchJob.render_odt,
                job_id=f"{self.job_prefix}-odt-{counters[FillBatchJob.TYPE_ODT]}",
                depends_on=Dependency(
                    jobs=[eskat_job.id, dafo_job.id], allow_failure=True
                ),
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
                kwargs={
                    "redis_odt_key": odt_key,
                    "recipient_id": recipient_id,
                    "out_dir": self.working_dir,
                },
            )
            jobs.append(odt_job)
            odt_job_chunk[recipient_id] = odt_job.id
            self.register_job(odt_job)

            # if len(odt_job_chunk) >= 10:
            #     # Run only one pdf job for every ~10 odts, because conversion
            #     # is faster in batches (involves system call to libreoffice)
            #     counters[FillBatchJob.TYPE_PDF] += 1
            #     pdf_job = queue.enqueue(
            #         f=FillBatchJob.render_pdf,
            #         job_id=f"{self.job_prefix}-pdf-{counters[FillBatchJob.TYPE_PDF]}",
            #         depends_on=Dependency(
            #             jobs=list(odt_job_chunk.values()), allow_failure=True
            #         ),
            #         on_success=FillBatchJob.on_success,
            #         on_failure=FillBatchJob.on_failure,
            #         result_ttl=3600,
            #         meta={
            #             "set_key": self.set_key,
            #             "job_type": FillBatchJob.TYPE_PDF,
            #             "batch_pk": self.batch.pk,
            #             "job_pk": self.pk,
            #             "items": list(odt_job_chunk.keys()),
            #             "in_total": True,
            #             # includes return value from FillBatchJob.render_pdf
            #             # in response to websocket
            #             "forward_return_value": True,
            #         },
            #         kwargs={
            #             "batch_pk": self.batch.pk,
            #             "template_pk": self.template.pk,
            #             "tax_year": self.tax_year,
            #             "out_dir": self.working_dir,
            #         },
            #     )
            #     print(f"pdf job {pdf_job.id}
            #     contains ids {list(odt_job_chunk.keys())}")
            #     odt_job_chunk = {}
            #     jobs.append(pdf_job)
            #     self.register_job(pdf_job)

        # TODO: Enqueue only a set number of pdf jobs,
        #  something like 1 for each 1000 ids, up to a maximum
        if len(odt_job_chunk) > 0:
            counters[FillBatchJob.TYPE_PDF] += 1
            pdf_job = queue.enqueue(
                f=FillBatchJob.render_pdf,
                job_id=f"{self.job_prefix}-pdf-{counters[FillBatchJob.TYPE_PDF]}",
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
                kwargs={
                    "batch_pk": self.batch.pk,
                    "template_pk": self.template.pk,
                    "tax_year": self.tax_year,
                    "work_dir": self.working_dir,
                },
            )
            print(f"pdf job {pdf_job.id} contains ids [{list(odt_job_chunk.keys())}]")
            jobs.append(pdf_job)
            # queue.enqueue_many([pdf_job])
            self.register_job(pdf_job)
            pdf_jobs[pdf_job.id] = list(odt_job_chunk.keys())

        pdf_key = f"shared:pdf:{self.pk}"
        redis_conn.set(pdf_key, pickle.dumps(pdf_jobs), ex=10 * 60 * 60)

        # pdf_job = queue.enqueue(
        #     f=FillBatchJob.render_pdf,
        #     job_id=f"{self.job_prefix}-pdf-{counters[FillBatchJob.TYPE_PDF]}",
        #     on_success=FillBatchJob.on_success,
        #     on_failure=FillBatchJob.on_failure,
        #     result_ttl=3600,
        #     meta={
        #         "set_key": self.set_key,
        #         "job_type": FillBatchJob.TYPE_PDF,
        #         "batch_pk": self.batch.pk,
        #         "job_pk": self.pk,
        #         "items": list(odt_job_chunk.keys()),
        #         "in_total": True,
        #         # includes return value from FillBatchJob.render_pdf
        #         # in response to websocket
        #         "forward_return_value": True,
        #     },
        #     kwargs={
        #         "batch_pk": self.batch.pk,
        #         "template_pk": self.template.pk,
        #         "tax_year": self.tax_year,
        #         "out_dir": self.working_dir,
        #     },
        # )
        # print(f"pdf job {pdf_job.id} contains ids [{list(odt_job_chunk.keys())}]")
        # jobs.append(pdf_job)
        # # queue.enqueue_many([pdf_job])
        # self.register_job(pdf_job)

        # cleanup_job = queue.enqueue(
        #     f=FillBatchJob.cleanup,
        #     job_id=f"{self.job_prefix}-cleanup-{uuid4().hex}",
        #     # Run even when dependent jobs have failed
        #     depends_on=Dependency(
        #         jobs=[job_data.id for job_data in jobs], allow_failure=True
        #     ),
        #     on_success=FillBatchJob.on_success,
        #     on_failure=FillBatchJob.on_failure,
        #     meta={
        #         "set_key": self.set_key,
        #         "job_type": FillBatchJob.TYPE_CLEANUP,
        #         "batch_pk": self.batch.pk,
        #         "job_pk": self.pk,
        #         "items": ["<all>"],
        #         "in_total": False,
        #         "db_store_progress": True,
        #     },
        #     kwargs={
        #         "batch_pk": self.batch.pk,
        #         "dir": self.working_dir,
        #         "odt_key": odt_key,
        #     },
        # )
        # self.register_job(cleanup_job)
        # jobs.append(cleanup_job)
        #
        # # Opryd redis-data om jobstatus
        # post_cleanup_job = queue.enqueue(
        #     f=FillBatchJob.post_cleanup,
        #     job_id=f"{self.job_prefix}-post-cleanup-{uuid4().hex}",
        #     depends_on=Dependency(jobs=[cleanup_job.id], allow_failure=True),
        #     # Ingen on_success; den ville lægge flere data i redis
        #     kwargs={
        #         "set_key": self.set_key,
        #     },
        # )
        # jobs.append(post_cleanup_job)
        # Do not register

        # TODO: Gem relevant data i DB.
        #  Det er data som vi vil vise i UI hvis man kommer ind dagen efter
        # * Er det relevant at gemme fejlbeskeder, jobstatus, antal gennemførte osv?

    @staticmethod
    def check_has_run():  # pragma: no cover
        if not settings.TESTING:
            connection: Redis = get_connection("default")
            current: Job | None = get_current_job()
            if current is not None:
                if connection.sismember(
                    f"{current.meta['set_key']}:{current.meta['job_type']}:completed",
                    current.id,
                ):
                    print(f"JOB {current.id} HAS ALREADY COMPLETED")

    @staticmethod
    def get_eskat_info(
        recipient_id: str, year: int, document_type: str, out_dir: Path | None = None
    ) -> JobResult:
        FillBatchJob.check_has_run()
        sleep(0.5)  # Vent lidt, så vi ikke overbelaster eSkat
        data = None
        latest_exception = None
        with EskatClient.from_settings() as eskat_client:
            retries = 10
            while retries > 0:  # pragma: no branch
                try:
                    data = eskat_client.fetch(
                        id=recipient_id, year=year, type=DocumentType(document_type)
                    ).to_dict()
                    if out_dir is not None:  # pragma: no cover
                        out_file = out_dir / f"{recipient_id}.eskat"
                        out_file.write_text(str(data))

                        out_file = out_dir / f"{recipient_id}.eskat.bin"
                        out_file.write_bytes(pickle.dumps(data))
                    break
                except Exception as e:
                    retries -= 1
                    latest_exception = e
        if not data:
            print(
                f"Failed to get eskat info for {recipient_id} "
                f"after 10 retries ({latest_exception})"
            )
            FillBatchJob.logger.exception(latest_exception)
            return JobResult(
                exception=latest_exception,
                failed_ids=[recipient_id],
            )
        return JobResult(job_result_data=data, completed_ids=[recipient_id])

    @staticmethod
    def get_dafo_info(recipient_id: str, out_dir: Path | None = None) -> JobResult:
        FillBatchJob.check_has_run()
        with DafoClient.from_settings() as dafo_client:
            try:
                data = dafo_client.fetch(id=recipient_id).to_dict()
                if out_dir is not None:  # pragma: no cover
                    out_file = out_dir / f"{recipient_id}.dafo"
                    out_file.write_text(str(data))
            except NotFoundException as e:
                FillBatchJob.logger.exception(e)
                return JobResult(
                    exception=e,
                    failed_ids=[recipient_id],
                )
        return JobResult(job_result_data=data, completed_ids=[recipient_id])

    @staticmethod
    def render_odt(redis_odt_key, recipient_id: str, out_dir: Path) -> JobResult:
        print("render odt")
        FillBatchJob.check_has_run()
        try:
            connection: Redis = get_connection("default")
            current: Job | None = get_current_job()
            assert current is not None
            contexts = {}
            for dependency in current.fetch_dependencies():
                if dependency is not None:
                    dependency_result: JobResult = cast(
                        JobResult, dependency.return_value()
                    )
                    if (
                        dependency_result is None
                        or dependency_result.job_result_data is None
                    ):
                        return JobResult(
                            exception=InputDataMissingException(
                                f"Missing input data from "
                                f"{dependency.meta['job_type']} in ODT rendering"
                            ),
                            failed_ids=[recipient_id],
                        )
                    contexts[dependency.meta["job_type"]] = (
                        dependency_result.job_result_data
                    )
            context = dict_merge(
                contexts.get(FillBatchJob.TYPE_DAFO, {}),
                contexts[FillBatchJob.TYPE_ESKAT],
            )
            registration_date = context.get("registration_date")
            odt_raw = connection.get(redis_odt_key)
            assert type(odt_raw) is bytes
            odt_data: List[Tuple[zipfile.ZipInfo, bytes]] = pickle.loads(odt_raw)
            out_filename: Path = out_dir / f"{recipient_id}.odt"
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
            FillBatchJob.logger.exception(e)
            return JobResult(
                exception=e,
                failed_ids=[recipient_id],
            )
        finally:
            print("odt job complete")

    @staticmethod
    def render_pdf(
        batch_pk: int, template_pk: int, tax_year: int, work_dir: Path
    ) -> JobResult:
        FillBatchJob.check_has_run()
        # Render a chunk of pdfs in one go

        connection: Redis = get_connection("default")
        current: Job | None = get_current_job()
        assert current is not None

        odt_pending_count: int = connection.scard(
            f"{current.meta['set_key']}:{FillBatchJob.TYPE_ODT}:pending"
        )
        odt_files: Set[str] = {
            file.stem for file in work_dir.iterdir() if file.suffix == ".odt"
        }
        pdf_files: Set[str] = {
            file.stem for file in work_dir.iterdir() if file.suffix == ".pdf"
        }
        missing_ids: Set[str] = odt_files - pdf_files

        # kør indtil odt_pending_count == 0 og pdf_files_count == odt_files_count
        # hvis pdf_files_count == odt_files_count og odt_pending_count > 0
        #     vent 1 sek
        # else
        #     konvertér chunks á 200 odts til pdf
        document_pk_map = {}
        completed_ids = []
        failed_ids: List[str] = []
        while len(missing_ids) > 0 or odt_pending_count > 0:
            print(f"odt_files: {len(odt_files)}")
            print(f"pdf_files: {len(pdf_files)}")
            print(f"missing_ids: {len(missing_ids)}")
            print(f"odt_pending_count: {odt_pending_count}")

            if len(missing_ids) > 0:
                chunk = list(missing_ids)[0:200]
                print(f"convert chunk {chunk}")

                odt_paths: Dict[str, Path] = {}
                for id in chunk:
                    temp_file = work_dir / f"{id}.pdf"
                    try:
                        temp_file.touch(exist_ok=False)
                        odt_paths[id] = work_dir / f"{id}.odt"
                    except FileExistsError:
                        print(f"filter out {id}")
                        # File exists, do not attempt to convert
                        pass

                if len(odt_paths) > 0:
                    print(f"Converting {len(odt_paths)} odt files to pdf")
                    pdf_dir, pdf_path_map = ODTUtil.to_pdf(odt_paths, work_dir)
                    for recipient_id, pdf_path in pdf_path_map.items():
                        if not pdf_path.is_file():
                            print(f"PDF file {pdf_path} doesn't exist")
                            continue
                        if pdf_path.stat().st_size == 0:
                            print(f"PDF file {pdf_path} is empty")
                            pdf_path.unlink()
                            continue

                        eskat_data = pickle.loads(
                            (work_dir / f"{recipient_id}.eskat.bin").read_bytes()
                        )
                        registration_date = eskat_data["registration_date"]

                        new_document = Document.create(
                            batch=batch_pk,
                            template=template_pk,
                            recipient_id=recipient_id,
                            tax_year=tax_year,
                            eskat_registration_date=registration_date,
                            file_path=pdf_path,
                            version=None,
                        )
                        document_pk_map[recipient_id] = new_document.pk
                        completed_ids.append(recipient_id)

            else:
                # No odt files are ready, but odt jobs are pending,
                # meaning more will come eventually
                sleep(2)

            odt_pending_count = connection.scard(
                f"{current.meta['set_key']}:{FillBatchJob.TYPE_ODT}:pending"
            )
            odt_files = {
                file.stem for file in work_dir.iterdir() if file.suffix == ".odt"
            }
            pdf_files = {
                file.stem for file in work_dir.iterdir() if file.suffix == ".pdf"
            }
            missing_ids = odt_files - pdf_files

        print(f"DONE. completed_ids: {completed_ids}")
        return JobResult(
            job_result_data=document_pk_map,
            completed_ids=completed_ids,
            failed_ids=failed_ids,
        )

        """
        odt_paths: Dict[str, Path] = {}
        registration_dates: Dict[str, datetime] = {}
        completed_ids = []
        failed_ids = []
        document_pk_map: Dict[str, int] = {}
        registration_date: datetime
        for dependency in current.fetch_dependencies():
            if dependency is not None:
                render_odt_result: JobResult = cast(
                    JobResult, dependency.return_value()
                )
                if render_odt_result.exception is not None:
                    failed_ids.extend(render_odt_result.failed_ids)

                    for recipient_id in render_odt_result.failed_ids:
                        # Store error with stacktrace
                        with tempfile.NamedTemporaryFile(
                            "w", dir=settings.MEDIA_ROOT
                        ) as error_dump:
                            error_dump_path = Path(error_dump.name)
                            TracebackException.from_exception(
                                render_odt_result.exception
                            ).print(file=error_dump)
                            error_document = Document.create(
                                batch=batch_pk,
                                template=template_pk,
                                recipient_id=recipient_id,
                                tax_year=tax_year,
                                eskat_registration_date=None,
                                file_path=error_dump_path,
                                version=None,
                                is_error=True,
                            )
                            document_pk_map[recipient_id] = error_document.pk

                else:
                    render_odt_result_data = render_odt_result.job_result_data
                    assert type(render_odt_result_data) is dict
                    recipient_id = render_odt_result_data["recipient_id"]
                    odt_path: Path = render_odt_result_data["out_filename"]
                    if odt_path.exists():
                        odt_paths[recipient_id] = odt_path
                        registration_dates[recipient_id] = render_odt_result_data[
                            "registration_date"
                        ]

        exception = None

        runs = 5
        while len(odt_paths) > 0 and runs > 0:
            if runs < 5:
                print(f"Rerun pdf for {odt_paths.keys()}")
            runs -= 1

            pdf_dir, pdf_path_map = ODTUtil.to_pdf(odt_paths, out_dir)
            for recipient_id in odt_paths.keys():
                try:
                    pdf_path: Path = pdf_path_map[recipient_id]
                    if pdf_path.exists():
                        registration_date = registration_dates[recipient_id]

                        new_document = Document.create(
                            batch=batch_pk,
                            template=template_pk,
                            recipient_id=recipient_id,
                            tax_year=tax_year,
                            eskat_registration_date=registration_date,
                            file_path=pdf_path,
                            version=None,
                        )
                        document_pk_map[recipient_id] = new_document.pk
                        completed_ids.append(recipient_id)
                except Exception as e:
                    exception = e
            for id in completed_ids:
                if id in odt_paths:
                    del odt_paths[id]

        if exception is not None:
            raise exception

        print(f"return {completed_ids}")
        return JobResult(
            job_result_data=document_pk_map,
            completed_ids=completed_ids,
            failed_ids=failed_ids,
        )
        """

    """
    @staticmethod
    def monitor_pdf(batch_pk: int, template_pk: int,
     tax_year: int, work_dir: Path, expected: int):
        connection: Redis = get_connection("default")
        current: Job | None = get_current_job()
        assert current is not None
        found: int = 0
        observer = Observer()

        def callback(file_path, count: int):
            if count >= expected:
                observer.stop()
            recipient_id: str = file_path.split("/")[-1].split(".")[0]
            eskat_data = pickle.loads(
                (work_dir / f"{recipient_id}.eskat.bin").read_bytes()
            )
            registration_date = eskat_data["registration_date"]
            new_document = Document.create(
                batch=batch_pk,
                template=template_pk,
                recipient_id=recipient_id,
                tax_year=tax_year,
                eskat_registration_date=registration_date,
                file_path=Path(pdf_path),
                version=None,
            )
            document_pk_map[recipient_id] = new_document.pk
            ForsJob.change_status(
                current,
                connection,
                FillBatchJob,
                JobResult(
                    job_result_data=document_pk_map,
                    completed_ids=[recipient_id],
                    failed_ids=[],
                ),
            )

        observer.schedule(
            RunningFileCounter(".pdf", 1, callback), str(work_dir), recursive=False
        )
        observer.start()
    """

    @staticmethod
    def cleanup(batch_pk: int, dir: Path, odt_key: str | None) -> JobResult:
        if str(dir.parent) == tempfile.gettempdir():
            for root, dirs, files in dir.walk(top_down=False):
                for name in files:
                    (root / name).unlink()
                for name in dirs:
                    (root / name).rmdir()
            dir.rmdir()
        if odt_key is not None:
            redis_conn = get_connection("default")
            redis_conn.delete(odt_key)
        FillBatchJob.objects.filter(batch_id=batch_pk).update(complete=True)
        return JobResult(completed_ids=["<all>"])

    @staticmethod
    def post_cleanup(set_key: str):  # type: ignore[override]
        ForsJob.post_cleanup(FillBatchJob, set_key)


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
    TYPE_CLEANUP = "cleanup"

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

    def run(self):
        redis_conn = get_connection("default")

        jobs: List[Job] = []
        queue = ForsJob.queue

        pdf_key = f"shared:pdf:{self.creation_job.pk}"
        pdf_jobs_raw = pickle.loads(redis_conn.get(pdf_key))
        pdf_jobs = {
            recipient_id: job_id
            for job_id, recipient_ids in pdf_jobs_raw.items()
            for recipient_id in recipient_ids
        }

        for recipient_id in self.recipient_ids:
            eboks_job = queue.enqueue(
                f=EboksSendJob.send_eboks,
                job_id=f"{self.job_prefix}-eboks-{uuid4().hex}",
                on_success=EboksSendJob.on_success,
                on_failure=EboksSendJob.on_failure,
                depends_on=[pdf_jobs[recipient_id]],
                meta={
                    "set_key": self.set_key,
                    "job_type": EboksSendJob.TYPE_EBOKS,
                    "batch_pk": self.batch.pk,
                    "job_pk": self.pk,
                    "items": [recipient_id],
                    "in_total": True,
                },
                kwargs={
                    "batch_pk": self.batch_id,
                    "recipient_id": recipient_id,
                },
            )
            jobs.append(eboks_job)
            self.register_job(eboks_job)

        job_ids = [job.id for job in jobs]
        jobs.append(
            queue.enqueue(
                f=EboksSendJob.cleanup,
                job_id=f"{self.job_prefix}-cleanup-{uuid4().hex}",
                on_success=EboksSendJob.on_success,
                on_failure=EboksSendJob.on_failure,
                depends_on=job_ids,
                meta={
                    "set_key": self.set_key,
                    "job_type": EboksSendJob.TYPE_EBOKS,
                    "batch_pk": self.batch.pk,
                    "job_pk": self.pk,
                    "in_total": True,
                },
                kwargs={
                    "job_pk": self.pk,
                },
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
            document: Document = Document.objects.get(
                batch_id=batch_pk, recipient_id=recipient_id, error=False
            )
            message: EboksMessage = document.send(client)
            return JobResult(
                completed_ids=[document.recipient_id],
                job_result_data={"message_id": message.message_id},
            )

    @staticmethod
    def cleanup(job_pk: int) -> JobResult:
        EboksSendJob.objects.filter(pk=job_pk).update(complete=True)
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
