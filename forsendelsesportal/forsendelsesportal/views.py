from django.db.models import Count
from django.views.generic import TemplateView
from django_tables2 import SingleTableView
from login.view_mixins import LoginRequiredMixin

from forsendelsesportal.models import Template
from forsendelsesportal.tables import TemplateTable


class RootView(LoginRequiredMixin, TemplateView):
    template_name = "forsendelsesportal/root.html"


class TemplateListView(SingleTableView):
    model = Template
    template_name = "forsendelsesportal/template/list.html"
    table_class = TemplateTable

    def get_queryset(self):
        return Template.objects.all().annotate(versions=Count("history_items"))
