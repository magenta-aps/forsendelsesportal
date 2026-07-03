from bs4 import BeautifulSoup
from django.urls import reverse

from forsendelsesportal.tests.base import (
    TemplateTestMixin,
    TestCase,
    ViewTestMixin,
)
from forsendelsesportal.views import TemplateListView


class TemplateModelTest(TemplateTestMixin, TestCase):
    pass


class TemplateListViewTest(TemplateTestMixin, ViewTestMixin, TestCase):
    view_class = TemplateListView

    def test_list(self):
        view, response = self.request_get(
            None, reverse("forsendelsesportal:template_list")
        )
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")
        html_table = soup.find("table")
        table_data = self.html_table_to_list(html_table)
        self.assertEqual(
            table_data,
            [
                [["Type"], ["Versioner"], ["Handlinger"]],
                [["Årsopgørelse"], ["1"], ["Redigér"]],
                [["Skattekort"], ["1"], ["Redigér"]],
                [["Informationsbrev"], ["1"], ["Redigér"]],
                [["Forskudsopgørelse"], ["1"], ["Redigér"]],
                [["Selvangivelse"], ["1"], ["Redigér"]],
            ],
        )
