import os

from django.conf import settings
from django.core.files.base import File
from django.db.models import Count, F, Window
from django.db.models.functions import DenseRank
from django.http.response import FileResponse, HttpResponseBadRequest
from django.urls import reverse
from django.views.generic import TemplateView, UpdateView
from django.views.generic.detail import BaseDetailView
from django_tables2 import SingleTableMixin, SingleTableView
from login.view_mixins import LoginRequiredMixin

from forsendelsesportal.forms import TemplateForm
from forsendelsesportal.models import Template
from forsendelsesportal.tables import TemplateTable, TemplateVersionTable


class RootView(LoginRequiredMixin, TemplateView):
    template_name = "forsendelsesportal/root.html"


class TemplateListView(SingleTableView):
    model = Template
    template_name = "forsendelsesportal/template/list.html"
    table_class = TemplateTable

    def get_queryset(self):
        return Template.objects.all().annotate(versions=Count("history_items"))


class TemplateDetailView(SingleTableMixin, UpdateView):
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


class TemplateDownloadView(BaseDetailView):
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
                filepath = os.path.join(
                    settings.MEDIA_ROOT,
                    self.object.history.order_by("history_date")[
                        int(version) - 1
                    ].template_file,
                )
            except IndexError:
                return HttpResponseBadRequest("Invalid version number")
            file = File(open(filepath, "rb"))
            filename = ".".join((str(self.object.document_type.label), version, "odt"))

        return FileResponse(
            streaming_content=file, filename=filename, as_attachment=True
        )
