import logging
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from traceback import print_exception
from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from common.views import show_error
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.messages import INFO
from django.core.files.base import File
from django.db.models import Count, F, Func, OuterRef, Subquery, Window
from django.db.models.functions import DenseRank
from django.http.response import (
    FileResponse,
    HttpResponse,
    HttpResponseBadRequest,
    JsonResponse,
)
from django.shortcuts import redirect
from django.template import defaultfilters
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.http import urlencode
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.generic import CreateView, FormView, TemplateView, UpdateView
from django.views.generic.detail import BaseDetailView, DetailView, SingleObjectMixin
from django.views.generic.edit import BaseFormView
from django.views.generic.list import BaseListView
from django_filters.views import FilterView
from django_tables2 import SingleTableMixin, SingleTableView
from login.models import User
from login.view_mixins import LoginRequiredMixin

from forsendelsesportal.clients import fetch_multiple
from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.data import DafoCompany, DafoPerson, EskatTaxCard
from forsendelsesportal.exceptions import (
    AlreadyApprovedException,
    AlreadySubmittedException,
    CannotApproveException,
    CannotRevokeException,
    MessageException,
)
from forsendelsesportal.filters import DocumentBatchFilter, DocumentFilter
from forsendelsesportal.forms import (
    ActionForm,
    BatchJobCreateForm,
    DocumentBatchApproveForm,
    DocumentBatchEboksTitleForm,
    DocumentBatchSubmitForApproveForm,
    DocumentCreateSingleForm,
    TemplateCreateForm,
    TemplateForm,
    TemplatePresetForm,
    TemplateRenderForm,
)
from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentStatus,
    DocumentType,
    EboksMessage,
    EboksSendJob,
    FillBatchJob,
    Template,
)
from forsendelsesportal.tables import (
    DocumentBatchTable,
    DocumentTable,
    EboksMessageTable,
    TemplateTable,
    TemplateVersionTable,
)
from forsendelsesportal.util import ResponseThen, opt_int
from forsendelsesportal.view_mixins import GetFormView

logger = logging.getLogger(__name__)


class RootView(LoginRequiredMixin, TemplateView):
    template_name = "forsendelsesportal/root.html"


################################################################################
# TEMPLATE VIEWS


class TemplateListView(LoginRequiredMixin, PermissionRequiredMixin, SingleTableView):
    model = Template
    template_name = "forsendelsesportal/template/list.html"
    table_class = TemplateTable
    permission_required = ["forsendelsesportal.list_template"]

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            **{
                **kwargs,
                "can_create": self.user.has_perm("forsendelsesportal.add_template")
                and len(TemplateCreateForm.available_types()) > 0,
            }
        )

    def get_queryset(self):
        return (
            Template.objects.all()
            .annotate(versions=Count("history_items"))
            .order_by("name")
        )


class TemplateCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Template
    template_name = "forsendelsesportal/template/create.html"
    form_class = TemplateCreateForm
    permission_required = ["forsendelsesportal.add_template"]
    success_url = reverse_lazy("forsendelsesportal:template_list")


class TemplateDetailView(
    LoginRequiredMixin, PermissionRequiredMixin, SingleTableMixin, UpdateView
):
    model = Template
    template_name = "forsendelsesportal/template/detail.html"
    table_class = TemplateVersionTable
    form_class = TemplateForm
    permission_required = ["forsendelsesportal.view_template"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        fields = {
            key: [] for key in sorted(list(self.object.get_document_fields().keys()))
        }
        for dataclass in (EskatTaxCard, DafoPerson, DafoCompany):
            for field in dataclass.get_keys():
                if field in fields:
                    fields[field].append(dataclass.__name__)
        context["fields"] = fields
        return context

    def get_table_data(self):
        return (
            self.object.history.all()
            .annotate(
                annotated_index=Window(
                    expression=DenseRank(),
                    order_by=[
                        F("history_date").asc(),
                    ],
                ),
            )
            .order_by("-annotated_index")
        )

    def form_valid(self, form):
        response = super().form_valid(form)
        logger.info(
            f"User '{self.request.user.username}' updated template {self.object.pk} "
            f"({self.object.document_type.label}) to version "
            f"{self.object.version_count} "
            f"(file {settings.MEDIA_ROOT}/{self.object.template_file.name})"
        )
        return response

    def get_success_url(self):
        return reverse(
            "forsendelsesportal:template_detail", kwargs={"pk": self.object.pk}
        )


class TemplateDownloadView(LoginRequiredMixin, PermissionRequiredMixin, BaseDetailView):
    model = Template
    permission_required = ["forsendelsesportal.view_template"]

    def render_to_response(self, context):
        version = self.request.GET.get("version")
        if version is None:
            # latest version
            file = self.object.template_file
            filename = ".".join((str(self.object.document_type.label), "odt"))
            int_version = self.object.version_count
        else:
            # older version
            try:
                int_version = int(version)
            except ValueError:
                int_version = 0
            if int_version < 1:
                logger.info(
                    f"User '{self.request.user.username}' attempted to downloaded "
                    f"template {self.object.pk} ({self.object.document_type.label}) "
                    f"version {version}, but no such version exists"
                )
                return HttpResponseBadRequest("Invalid version number")
            try:
                filepath = Path(settings.MEDIA_ROOT) / self.object.path(int_version)
            except IndexError:
                logger.info(
                    f"User '{self.request.user.username}' attempted to downloaded "
                    f"template {self.object.pk} ({self.object.document_type.label}) "
                    f"version {version}, but no such version exists"
                )
                return HttpResponseBadRequest("Invalid version number")
            file = File(open(filepath, "rb"))
            filename = ".".join((str(self.object.document_type.label), version, "odt"))

        logger.info(
            f"User '{self.request.user.username}' downloaded template {self.object.pk} "
            f"({self.object.document_type.label}) version {int_version} "
            f"(file {settings.MEDIA_ROOT}/{self.object.template_file.name})"
        )

        return FileResponse(
            streaming_content=file, filename=filename, as_attachment=True
        )


class TemplateRenderFormView(
    LoginRequiredMixin, PermissionRequiredMixin, DetailView, FormView
):
    model = Template
    form_class = TemplateRenderForm
    template_name = "forsendelsesportal/template/render.html"
    permission_required = ["forsendelsesportal.view_template"]

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["template"] = self.object
        return kwargs

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        version = opt_int(self.request.GET.get("version"))
        url_data = {
            key: value
            for key, value in form.cleaned_data.items()
            if value not in ("", None)
        }
        if version is not None:
            url_data["version"] = version
        pdf_url = (
            reverse("forsendelsesportal:template_render", kwargs={"pk": self.object.pk})
            + "?"
            + urlencode(url_data)
        )
        return self.render_to_response(
            self.get_context_data(form=form, pdf_url=pdf_url)
        )


@method_decorator(xframe_options_sameorigin, name="dispatch")
class TemplateRenderOutputView(
    LoginRequiredMixin, PermissionRequiredMixin, DetailView, GetFormView
):
    model = Template
    form_class = TemplateRenderForm
    permission_required = ["forsendelsesportal.view_template"]

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["template"] = self.object
        return kwargs

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().get(request, *args, **kwargs)

    def render_to_response(self, context, **response_kwargs):
        try:
            version = opt_int(self.request.GET.get("version"))
            recipient_id = self.request.GET.get("recipient_id")
            tax_year = opt_int(self.request.GET.get("tax_year"))
            if recipient_id is not None and tax_year is not None:
                data = fetch_multiple(recipient_id, tax_year, self.object.type)
                for key, value in context["form"].cleaned_data.items():
                    if value not in ("", None):
                        data[key] = value
            else:
                data = context["form"].cleaned_data
            temp_dir, pdf_path_map = self.object.render(
                {"default": data}, version=version
            )
            try:
                pdf_file_path = pdf_path_map["default"]
                return FileResponse(
                    streaming_content=File(open(pdf_file_path, "rb")),
                    filename="preview.pdf",
                )
            finally:
                for file in temp_dir.iterdir():
                    file.unlink()
                temp_dir.rmdir()
        except MessageException as e:
            return HttpResponse(
                content=e.message.encode("utf-8"),
                content_type="text/plain",
            )


class TemplateRenderPresetView(LoginRequiredMixin, FormView):
    form_class = TemplatePresetForm

    def form_valid(self, form):
        cpr = form.cleaned_data["cpr"]
        if cpr:
            output = {}
            for response in EskatClient.load_dummy_data(cpr):
                if type(response) is EskatTaxCard:
                    output.update(response.to_dict())
            for response in DafoClient.load_dummy_data(cpr):
                output.update(response.to_dict())
            for key, value in output.items():
                if type(value) is datetime:
                    output[key] = defaultfilters.date(value, "j. F Y")
                if type(value) is Decimal:
                    output[key] = value.quantize(Decimal("0.01"))
            return JsonResponse(output)
        return JsonResponse({})


class TemplateGuideView(TemplateView):
    template_name = "forsendelsesportal/template/guide.html"

    data_fields = [
        (
            "Når modtageren er en person",
            "Data fra datafordeleren",
            sorted(DafoPerson.get_keys()),
        ),
        (
            "Når modtageren er en virksomhed",
            "Data fra datafordeleren",
            sorted(DafoCompany.get_keys()),
        ),
        (
            "Når skabelonen er af typen Skattekort",
            "Data fra eSkat",
            sorted(EskatTaxCard.get_keys()),
        ),
        # TODO: Flere dokumenttyper
    ]

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            **{
                **kwargs,
                "field_name_groups": self.data_fields,
            }
        )


################################################################################
# BATCH VIEWS


class DocumentBatchListView(
    LoginRequiredMixin, PermissionRequiredMixin, SingleTableMixin, FilterView
):
    model = DocumentBatch
    template_name = "forsendelsesportal/documentbatch/list.html"
    table_class = DocumentBatchTable
    filterset_class = DocumentBatchFilter
    permission_required = [
        "forsendelsesportal.view_documentbatch",
        "forsendelsesportal.list_documentbatch",
    ]

    def get_queryset(self):
        return (
            DocumentBatch.objects.all()
            .annotate(
                document_count=Subquery(
                    Document.objects.filter(batch=OuterRef("pk"))
                    .order_by()
                    .annotate(count=Func(F("id"), function="Count"))
                    .values("count")
                )
            )
            .select_related("template")
        )


class DocumentBatchCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = DocumentBatch
    form_class = BatchJobCreateForm
    template_name = "forsendelsesportal/documentbatch/create.html"
    permission_required = [
        "forsendelsesportal.add_documentbatch",
    ]

    def form_valid(self, form):
        self.object: DocumentBatch = form.save(commit=False)
        self.object.template_version = self.object.template.version_count
        self.object.creator = self.user
        self.object.save()
        job = FillBatchJob(
            batch=self.object,
            recipient_ids=form.recipient_id_list,
            tax_year=form.cleaned_data["tax_year"],
            extra_context={
                name: form.cleaned_data[name]
                for name in form.custom_fields
                if form.cleaned_data[name] is not None
            },
        )
        job.save()
        # Vi oplever at selvom job.run() burde returnere hurtigt, lader det til at
        # vi først kommer tilbage fra den efter en del jobs er kørt.
        # Der kan gå 10-15 sekunder. Har prøvet forskellige tilgange
        # (scheduleret kørsel hjalp, men gjorde at dependencies blev ignoreret),
        # så nu returnerer vi til klienten først, og starter jobregistreringen bagefter

        return ResponseThen(
            redirect(
                reverse("forsendelsesportal:batch_view", kwargs={"pk": self.object.pk})
            ),
            job.run,
        )


class DocumentBatchDetailView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    model = DocumentBatch
    template_name = "forsendelsesportal/documentbatch/detail.html"
    permission_required = [
        "forsendelsesportal.view_documentbatch",
    ]

    def get_context_data(self, **kwargs):
        batch: DocumentBatch = self.object
        context = super().get_context_data(**kwargs)

        document_data = self.object.document_set.values(
            "recipient_id",
            "pk",
            "error",
            "status",
        )

        document_id_map = {item["recipient_id"]: item["pk"] for item in document_data}

        completed_document_recipients = list(
            {item["recipient_id"] for item in document_data if not item["error"]}
        )
        failed_document_recipients = list(
            {item["recipient_id"] for item in document_data if item["error"]}
        )
        sent_document_recipient_ids = list(
            {
                item["recipient_id"]
                for item in document_data
                if item["status"]
                in (
                    DocumentStatus.PRINTED,
                    DocumentStatus.PRINT_QUEUED,
                    DocumentStatus.SENT,
                )
            }
        )
        failed_send_recipient_ids = list(
            {
                item["recipient_id"]
                for item in document_data
                if item["status"] in (DocumentStatus.FAILED,)
            }
        )

        context["job_data"] = {
            "batch_pk": batch.pk,
            "set_key": f"rq:ctx:{batch.pk}",
            "eboks_url": reverse(
                "forsendelsesportal:batch_eboks", kwargs={"pk": batch.pk}
            ),
            "document_id_map": document_id_map,
            "create": {
                "completed_document_ids": completed_document_recipients,
                "failed_document_ids": failed_document_recipients,
                "progress_bars": [
                    # (FillBatchJob.TYPE_ESKAT, "eSkat"),
                    # (FillBatchJob.TYPE_DAFO, "Datafordeler"),
                    (FillBatchJob.TYPE_ODT, _("Brevfletning")),
                    (FillBatchJob.TYPE_PDF, _("PDF-rendering")),
                    (FillBatchJob.TYPE_CLEANUP, _("Oprydning")),
                ],
            },
            "send": {
                "completed_document_ids": sent_document_recipient_ids,
                "failed_document_ids": failed_send_recipient_ids,
                "total_counts": {"eboks": len(completed_document_recipients)},
                "progress_bars": [
                    (EboksSendJob.TYPE_EBOKS, _("Eboks-forsendelse")),
                ],
            },
        }

        try:
            create_job: FillBatchJob = self.object.fillbatchjob
            count = len(create_job.recipient_ids)
            context["job_data"]["recipient_ids"] = create_job.recipient_id_list
            context["job_data"]["create"].update(
                {
                    "job_pk": create_job.pk,
                    "progress_data": create_job.progress_data,
                    "id_map_base_url": reverse(
                        "forsendelsesportal:batch_id_map", kwargs={"pk": batch.pk}
                    ),
                    "total_counts": {
                        "total": 2 * count,  # odt+pdf
                        # FillBatchJob.TYPE_ESKAT: count,
                        # FillBatchJob.TYPE_DAFO: count,
                        FillBatchJob.TYPE_ODT: count,
                        FillBatchJob.TYPE_PDF: count,
                        FillBatchJob.TYPE_CLEANUP: 1,
                    },
                }
            )
        except DocumentBatch.fillbatchjob.RelatedObjectDoesNotExist:
            pass

        eboks_job: EboksSendJob = self.object.ebokssendjob_set.order_by(
            "-created"
        ).first()
        if eboks_job:
            count = len(eboks_job.recipient_ids)
            context["job_data"]["send"].update(
                {
                    "job_pk": eboks_job.pk,
                    "progress_data": eboks_job.progress_data,
                    "total_counts": {
                        "total": count,
                        EboksSendJob.TYPE_EBOKS: count,
                        EboksSendJob.TYPE_CLEANUP: 1,
                    },
                }
            )

        context["flow"] = batch.flow

        return context


class DocumentBatchIdMapView(BaseListView):
    def get_queryset(self):
        return Document.objects.filter(batch=self.kwargs["pk"])

    def render_to_response(self, context):
        return JsonResponse(
            {
                "completed_ids": {
                    item["recipient_id"]: item["pk"]
                    for item in context["object_list"]
                    .filter(error=False)
                    .values("pk", "recipient_id")
                },
                "failed_ids": {
                    item["recipient_id"]: item["pk"]
                    for item in context["object_list"]
                    .filter(error=True)
                    .values("pk", "recipient_id")
                },
            }
        )


class DocumentBatchEboksSendView(SingleObjectMixin, View):
    model = DocumentBatch

    def post(self, request, *args, **kwargs):
        batch = self.get_object()
        try:
            creation_job: FillBatchJob | None = batch.fillbatchjob
            recipient_ids = creation_job.recipient_ids
        except DocumentBatch.fillbatchjob.RelatedObjectDoesNotExist:
            creation_job = None
            recipient_ids = batch.document_set.filter(error=False).values_list(
                "recipient_id", flat=True
            )
        if EboksSendJob.objects.filter(batch=batch, complete=False).exists():
            return JsonResponse(
                {"error": "Running eboks job for this batch already exists"}
            )
        job: EboksSendJob = EboksSendJob(
            batch=batch,
            creation_job=creation_job,
            recipient_ids=recipient_ids,
        )
        job.save()
        job.run()
        return JsonResponse({"message": "Job started"})


class DocumentBatchSubmitForApprovalView(
    SingleObjectMixin, PermissionRequiredMixin, BaseFormView
):
    model = DocumentBatch
    form_class = DocumentBatchSubmitForApproveForm
    permission_required = [
        "forsendelsesportal.submit_documentbatch",
    ]

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        batch: DocumentBatch = self.get_object()
        user = self.request.user
        assert isinstance(user, User)

        revoke = form.cleaned_data["revoke"]
        try:
            batch.submit_for_approval(user, revoke)
            batch.send_flow()
            if revoke:
                return JsonResponse({"message": "Submission for approval revoked"})
            else:
                return JsonResponse({"message": "Submitted for approval"})
        except AlreadySubmittedException:
            batch.send_flow()
            return JsonResponse({"message": "Already submitted for approval"})
        except CannotRevokeException as e:
            return JsonResponse({"message": e.message}, status=409)


class DocumentBatchApprovalView(
    SingleObjectMixin, PermissionRequiredMixin, BaseFormView
):
    model = DocumentBatch
    form_class = DocumentBatchApproveForm
    permission_required = [
        "forsendelsesportal.approve_documentbatch",
    ]

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        batch: DocumentBatch = self.get_object()
        user = self.request.user
        assert isinstance(user, User)

        revoke = form.cleaned_data["revoke"]
        try:
            batch.approve(user, revoke)
            batch.send_flow()
            if revoke:
                return JsonResponse({"message": "Approval revoked"})
            else:
                return JsonResponse({"message": "Approved"})
        except AlreadyApprovedException:
            batch.send_flow()
            return JsonResponse({"message": "Already approved"})
        except CannotApproveException as e:
            return JsonResponse({"message": e.message}, status=409)
        except CannotRevokeException as e:
            return JsonResponse({"message": e.message})


class DocumentBatchEboksTitleView(PermissionRequiredMixin, UpdateView):
    model = DocumentBatch
    form_class = DocumentBatchEboksTitleForm
    permission_required = [
        "forsendelsesportal.change_documentbatch",
    ]
    # TODO: Begræns så nogle brugere kun kan opdatere deres egne

    def form_valid(self, form):
        """If the form is valid, save the associated model."""
        self.object: DocumentBatch = form.save()

        try:
            async_to_sync(get_channel_layer().group_send)(
                f"batch_{self.object.pk}",
                {"type": "model.message", "title": self.object.eboks_title},
            )
        except Exception:  # pragma: no cover
            # Do not let an exception here trip up the rest of the code
            pass

        return JsonResponse({"message": "Title updated"})


################################################################################
# DOCUMENT VIEWS


class DocumentListView(
    LoginRequiredMixin, PermissionRequiredMixin, SingleTableMixin, FilterView
):
    model = Document
    template_name = "forsendelsesportal/document/list.html"
    table_class = DocumentTable
    filterset_class = DocumentFilter
    permission_required = ["forsendelsesportal.list_document"]

    def get_queryset(self):
        return (
            Document.objects.all()
            .annotate(eboks_message_count=Count("eboksmessage"))
            .select_related("batch", "batch__template")
        )


class DocumentDownloadView(LoginRequiredMixin, PermissionRequiredMixin, BaseDetailView):
    model = Document
    permission_required = ["forsendelsesportal.view_document"]

    def render_to_response(self, context):
        version = self.request.GET.get("version")
        if version is None:
            # latest version
            file = self.object.document
            version = self.object.version

        else:
            # older version
            try:
                int_version = int(version)
            except ValueError:
                return HttpResponseBadRequest("Invalid version number")
            if int_version < 1:
                return HttpResponseBadRequest("Invalid version number")
            try:
                filepath = Path(settings.MEDIA_ROOT) / self.object.path(int(version))
            except IndexError:
                return HttpResponseBadRequest("Invalid version number")
            file = File(open(filepath, "rb"))
        as_attachment: bool = self.request.GET.get("download", "true") in ("true", "1")
        if self.object.error:
            filename = f"{self.object.pk}_{version}.txt"
        else:
            filename = f"{self.object.pk}_{version}.pdf"
        logger.info(
            f"User '{self.request.user.username}' downloaded document "
            f"{self.object.pk} version {version} "
            f"(file {settings.MEDIA_ROOT}/{file.name})"
        )
        return FileResponse(
            streaming_content=file, filename=filename, as_attachment=as_attachment
        )


class DocumentSendView(
    LoginRequiredMixin, PermissionRequiredMixin, SingleObjectMixin, FormView
):
    form_class = ActionForm
    model = Document
    permission_required = ["forsendelsesportal.send_document"]

    def form_valid(self, form):
        document: Document = self.get_object()
        document.save_status(DocumentStatus.QUEUED)
        logger.info(
            f"User '{self.request.user.username}' requested document "
            f"{document.pk} to be sent"
        )
        try:
            document.send()
            messages.add_message(
                self.request, INFO, _("Dokumentet blev sendt"), fail_silently=True
            )
        except MessageException as e:
            return show_error(self.request, e.message, e.__class__.__name__)
        return redirect(form.cleaned_data["success_url"])


class DocumentView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    model = Document
    template_name = "forsendelsesportal/document/detail.html"
    permission_required = ["forsendelsesportal.view_document"]


class DocumentCreateSingleView(
    LoginRequiredMixin, PermissionRequiredMixin, GetFormView, FormView
):
    form_class = DocumentCreateSingleForm
    template_name = "forsendelsesportal/document/create_single.html"
    permission_required = ["forsendelsesportal.create_from_link_documentbatch"]

    def form_valid(self, form: DocumentCreateSingleForm, *args, **kwargs):
        try:
            template_type = form.cleaned_data["type"]
            recipient_id = form.cleaned_data["recipient_id"]
            tax_year = form.cleaned_data["tax_year"]

            existing_document: Document | None = (
                Document.objects.filter(
                    recipient_id=recipient_id,
                    tax_year=tax_year,
                    batch__template__type=template_type,
                )
                .order_by("-eskat_registration_date", "-pk")
                .first()
            )
            if existing_document is not None:
                document, updated = existing_document.update_from_data()

                if updated:
                    logger.info(
                        f"User '{self.request.user.username}' updated document "
                        f"{existing_document.pk} from base data "
                        f"(type={template_type}, recipient_id={recipient_id}, "
                        f"tax_year={tax_year}), resulting in document {document.pk}"
                    )
                else:
                    logger.info(
                        f"User '{self.request.user.username}' requested update of "
                        f"document {existing_document.pk} from base data "
                        f"(type={template_type}, recipient_id={recipient_id}, "
                        f"tax_year={tax_year}), but document was already up to date"
                    )
                return redirect(
                    reverse(
                        "forsendelsesportal:document_view",
                        kwargs={"pk": document.pk},
                    )
                )

            batch: DocumentBatch = form.save()
            context = fetch_multiple(
                recipient_id, tax_year, DocumentType(template_type)
            )
            batch.create_documents(contexts={recipient_id: context}, tax_year=tax_year)
            document_id = batch.document_set.values_list("pk", flat=True)[0]

            logger.info(
                f"User '{self.request.user.username}' generated new document "
                f"{document_id} from base data (type={template_type}, "
                f"recipient_id={recipient_id}, tax_year={tax_year})"
            )
            return redirect(
                reverse("forsendelsesportal:document_view", kwargs={"pk": document_id})
            )
        except Exception as e:
            print_exception(e)
            logger.info(
                f"User '{self.request.user.username}' tried to generate document "
                f"from base data (type={template_type}, recipient_id={recipient_id}, "
                f"tax_year={tax_year}), but got exception"
            )
            logger.exception(e)
            return show_error(self.request, str(e))


class EboksMessageListView(
    LoginRequiredMixin, PermissionRequiredMixin, SingleTableView
):
    model = EboksMessage
    template_name = "forsendelsesportal/eboksmessage/list.html"
    table_class = EboksMessageTable
    permission_required = ["forsendelsesportal.list_eboksmessage"]

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        return super().get_context_data(
            **{
                "document_pk": self.kwargs["document_pk"],
                **kwargs,
            }
        )

    def get_queryset(self):
        return EboksMessage.objects.filter(document_id=self.kwargs["document_pk"])
