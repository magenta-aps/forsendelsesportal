from django.views.generic import TemplateView
from login.view_mixins import LoginRequiredMixin


class RootView(LoginRequiredMixin, TemplateView):
    template_name = "forsendelsesportal/root.html"
