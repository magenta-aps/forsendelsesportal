from concurrent.futures import Future, as_completed
from concurrent.futures.thread import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable

from common.views import show_error
from django.conf import settings
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.files.base import File
from django.db.models import Count, F, Func, OuterRef, Subquery, Window
from django.db.models.functions import DenseRank
from django.http.response import (
    FileResponse,
    HttpResponseBadRequest,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.http import urlencode
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.generic import CreateView, FormView, TemplateView, UpdateView
from django.views.generic.detail import BaseDetailView, DetailView, SingleObjectMixin
from django_filters.views import FilterView
from django_tables2 import SingleTableMixin, SingleTableView
from login.view_mixins import LoginRequiredMixin

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.data import (
    DafoCompany,
    DafoPerson,
    EskatReportF1,
    EskatReportF4,
    EskatResponse,
)
from forsendelsesportal.filters import DocumentBatchFilter, DocumentFilter
from forsendelsesportal.forms import (
    ActionForm,
    DocumentSingleBatchForm,
    TemplateForm,
    TemplatePresetForm,
    TemplateRenderForm,
)
from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentStatus,
    EboksMessage,
    Template,
)
from forsendelsesportal.tables import (
    DocumentBatchTable,
    DocumentTable,
    EboksMessageTable,
    TemplateTable,
    TemplateVersionTable,
)
from forsendelsesportal.util import opt_int
from forsendelsesportal.view_mixins import GetFormView


class RootView(LoginRequiredMixin, TemplateView):
    template_name = "forsendelsesportal/root.html"


class TemplateListView(LoginRequiredMixin, SingleTableView):
    model = Template
    template_name = "forsendelsesportal/template/list.html"
    table_class = TemplateTable

    def get_queryset(self):
        return Template.objects.all().annotate(versions=Count("history_items"))


class TemplateDetailView(LoginRequiredMixin, SingleTableMixin, UpdateView):
    model = Template
    template_name = "forsendelsesportal/template/detail.html"
    table_class = TemplateVersionTable
    form_class = TemplateForm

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

    def get_success_url(self):
        return reverse(
            "forsendelsesportal:template_detail", kwargs={"pk": self.object.pk}
        )


class TemplateDownloadView(LoginRequiredMixin, BaseDetailView):
    model = Template

    def render_to_response(self, context):
        version = self.request.GET.get("version")
        if version is None:
            # latest version
            file = self.object.template_file
            filename = ".".join((str(self.object.document_type.label), "odt"))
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
            filename = ".".join((str(self.object.document_type.label), version, "odt"))

        return FileResponse(
            streaming_content=file, filename=filename, as_attachment=True
        )


class TemplateRenderFormView(LoginRequiredMixin, DetailView, FormView):
    model = Template
    form_class = TemplateRenderForm
    template_name = "forsendelsesportal/template/render.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["eskat_preset"] = EskatClient.get_dummy_cprs()
        return kwargs

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        pdf_url = (
            reverse("forsendelsesportal:template_render", kwargs={"pk": self.object.pk})
            + "?"
            + urlencode(
                {
                    key: value
                    for key, value in form.cleaned_data.items()
                    if value not in (None, "")
                }
            )
        )
        return self.render_to_response(
            self.get_context_data(form=form, pdf_url=pdf_url)
        )


@method_decorator(xframe_options_sameorigin, name="dispatch")
class TemplateRenderOutputView(LoginRequiredMixin, DetailView, GetFormView):
    model = Template
    form_class = TemplateRenderForm

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().get(request, *args, **kwargs)

    def render_to_response(self, context, **response_kwargs):
        form = context["form"]
        version = opt_int(self.request.GET.get("version"))

        form_data = form.cleaned_data
        temp_dir, pdf_path_map = self.object.render(
            {"default": form_data}, version=version
        )
        try:
            pdf_file_path = pdf_path_map["default"]
            return FileResponse(
                streaming_content=File(open(pdf_file_path, "rb")),
                filename="preview.pdf",
            )
        finally:
            temp_dir.cleanup()


class TemplateRenderPresetView(LoginRequiredMixin, FormView):
    form_class = TemplatePresetForm

    def form_valid(self, form):
        eskat = form.cleaned_data["eskat"]
        if eskat:
            output = {}
            for response in EskatClient.load_dummy_data(eskat):
                output.update(response.to_dict())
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
            sorted(set(EskatReportF4.get_keys() + EskatReportF1.get_keys())),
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


class DocumentBatchListView(LoginRequiredMixin, SingleTableMixin, FilterView):
    model = DocumentBatch
    template_name = "forsendelsesportal/documentbatch/list.html"
    table_class = DocumentBatchTable
    filterset_class = DocumentBatchFilter

    def get_queryset(self):
        return DocumentBatch.objects.all().annotate(
            document_count=Subquery(
                Document.objects.filter(batch=OuterRef("pk"))
                .order_by()
                .annotate(count=Func(F("id"), function="Count"))
                .values("count")
            )
        )


class DocumentListView(LoginRequiredMixin, SingleTableMixin, FilterView):
    model = Document
    template_name = "forsendelsesportal/document/list.html"
    table_class = DocumentTable
    filterset_class = DocumentFilter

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
            version = self.object.history.count()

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
        filename = f"{self.object.pk}_{version}.pdf"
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
        document.send()
        return redirect(form.cleaned_data["success_url"])


class EboksMessageListView(LoginRequiredMixin, SingleTableView):
    model = EboksMessage
    template_name = "forsendelsesportal/eboksmessage/list.html"
    table_class = EboksMessageTable

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        return super().get_context_data(
            **{
                "document_pk": self.kwargs["document_pk"],
                **kwargs,
            }
        )

    def get_queryset(self):
        return EboksMessage.objects.filter(document_id=self.kwargs["document_pk"])


class DocumentBatchView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    model = DocumentBatch
    template_name = "forsendelsesportal/documentbatch/detail.html"
    permission_required = ["forsendelsesportal.view_documentbatch"]

    def get_context_data(self, **kwargs):
        document_pk = opt_int(self.request.GET.get("document"))
        if document_pk:
            document = get_object_or_404(Document, batch=self.object, pk=document_pk)
            document_count = 1
            # Send this document in particular
            send_url = reverse(
                "forsendelsesportal:document_send", kwargs={"pk": document.pk}
            )
        else:
            document = self.object.document_set.order_by("id").first()

            document_count = self.object.document_set.count()
            # Send whole batch (which may contain several documents, or only one)
            send_url = reverse(
                "forsendelsesportal:batch_send", kwargs={"pk": self.object.pk}
            )
        return super().get_context_data(
            **{
                **kwargs,
                "first_document": document,
                "document_count": document_count,
                "send_url": send_url,
            }
        )


class DocumentBatchSendView(
    LoginRequiredMixin, PermissionRequiredMixin, SingleObjectMixin, FormView
):
    form_class = ActionForm
    model = DocumentBatch
    permission_required = ["forsendelsesportal.send_document"]

    def form_valid(self, form):
        batch: DocumentBatch = self.get_object()
        for document in batch.document_set.filter(
            status=DocumentStatus.GENERATED
        ):  # TODO: baggrundsproces
            document.send()
        return redirect(form.cleaned_data["success_url"])


class DocumentBatchCreateSingleView(
    LoginRequiredMixin, PermissionRequiredMixin, GetFormView, CreateView
):
    model = DocumentBatch
    form_class = DocumentSingleBatchForm
    template_name = "forsendelsesportal/documentbatch/create_single.html"
    permission_required = ["forsendelsesportal.create_from_link_documentbatch"]

    def get(self, request, *args, **kwargs):
        self.object = None
        return super().get(request, *args, **kwargs)

    def form_valid(self, form: DocumentSingleBatchForm, *args, **kwargs):
        try:
            template_type = form.cleaned_data["type"]
            recipient_id = form.cleaned_data["recipient_id"]
            tax_year = form.cleaned_data["tax_year"]
            eskat_data: Iterable[EskatResponse] | None = None

            existing_document: Document | None = (
                Document.objects.filter(
                    recipient_id=recipient_id,
                    tax_year=tax_year,
                    batch__template__type=template_type,
                )
                .order_by("-eskat_registration_date")
                .first()
            )
            if existing_document is not None:
                eskat_data = list(
                    EskatClient.from_settings().fetch(recipient_id, year=tax_year)
                )
                latest_eskat_registration_date = (
                    EskatResponse.get_latest_registration_date(eskat_data)
                )
                if (
                    latest_eskat_registration_date is not None
                    and existing_document.eskat_registration_date is not None
                    and (
                        latest_eskat_registration_date
                        <= existing_document.eskat_registration_date
                    )
                ):
                    # Eskat does not have newer data than existing document
                    return redirect(
                        reverse(
                            "forsendelsesportal:batch_view",
                            kwargs={"pk": existing_document.batch_id},
                        )
                        + "?"
                        + urlencode({"document": existing_document.pk})
                    )

            self.object: DocumentBatch = form.save()
            context = {}
            futures = []
            with (
                DafoClient.from_settings() as dafo_client,
                EskatClient.from_settings() as eskat_client,
                ThreadPoolExecutor(max_workers=2) as executor,
            ):
                futures.append(executor.submit(dafo_client.fetch, id=recipient_id))

                if eskat_data is not None:
                    # If we already fetched eskat_data as part of determining
                    # if an existing document has recent data, do not call
                    # a second time, but reuse the fetched data
                    future: Future = Future()
                    future.set_result(eskat_data)
                    futures.append(future)
                else:
                    futures.append(
                        executor.submit(
                            eskat_client.fetch, id=recipient_id, year=tax_year
                        )
                    )

                for future in as_completed(futures):
                    responses = future.result()
                    for response in responses:
                        context.update(response.to_dict())

            self.object.create_documents(
                contexts={recipient_id: context}, tax_year=tax_year
            )
            return redirect(self.get_success_url())
        except Exception as e:
            return show_error(self.request, str(e))

    def get_success_url(self):
        return reverse("forsendelsesportal:batch_view", kwargs={"pk": self.object.pk})
