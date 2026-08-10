import dataclasses
import json
import os
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bs4 import BeautifulSoup
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import FileResponse
from django.http.response import JsonResponse
from django.test import override_settings
from django.urls import reverse
from django.utils.formats import localize
from django.utils.timezone import get_default_timezone
from unittest_parametrize import ParametrizedTestCase, parametrize

from forsendelsesportal.data import EskatReportF4
from forsendelsesportal.models import Template
from forsendelsesportal.tests.base import (
    TemplateTestMixin,
    TestCase,
    ViewTestMixin,
)
from forsendelsesportal.views import (
    TemplateDetailView,
    TemplateDownloadView,
    TemplateListView,
    TemplateRenderFormView,
    TemplateRenderOutputView,
    TemplateRenderPresetView,
)


class TemplateModelTest(TemplateTestMixin, TestCase):
    def test_full_path(self):
        self.assertTrue(
            self.template1.full_path().startswith,
            "/tmp/storage-test/message_templates/FS/template",
        )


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
                [["Årsopgørelse"], ["3"], ["Åbn"]],
                [["Skattekort"], ["1"], ["Åbn"]],
                [["Informationsbrev"], ["1"], ["Åbn"]],
                [["Forskudsopgørelse"], ["1"], ["Åbn"]],
                [["Selvangivelse"], ["1"], ["Åbn"]],
            ],
        )


class TemplateDetailViewTest(TemplateTestMixin, ViewTestMixin, TestCase):
    view_class = TemplateDetailView

    def test_view(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_get(
            None,
            reverse("forsendelsesportal:template_detail", kwargs=params),
            kwargs=params,
        )
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")

        # Check current version download button
        current_version_download_button = soup.find(id="current_version_download")
        self.assertIsNotNone(current_version_download_button)
        self.assertEqual(
            current_version_download_button["href"],
            reverse("forsendelsesportal:template_download", kwargs=params),
        )

        # Check versions table
        html_table = soup.find("table")
        table_data = self.html_table_to_list(html_table)
        tz = get_default_timezone()
        dates = [
            localize(date.astimezone(tz))
            for date in self.template1.history.order_by("-history_date").values_list(
                "history_date", flat=True
            )
        ]
        self.assertEqual(
            table_data,
            [
                [["Version"], ["Ændringsdato"], ["Handlinger"]],
                [["3 (aktuel version)"], [dates[0]], ["Download", "Vis rendering"]],
                [["2"], [dates[1]], ["Download", "Vis rendering"]],
                [["1"], [dates[2]], ["Download", "Vis rendering"]],
            ],
        )

    def test_upload(self):
        old_version_count = self.template1.history.count()
        params = {"pk": self.template1.pk}
        data = {
            "template_file": SimpleUploadedFile(
                name="new.odt",
                content=b"Ny version",
                content_type="application/vnd.oasis.opendocument.text",
            )
        }
        view, response = self.request_post(
            None,
            reverse("forsendelsesportal:template_detail", kwargs=params),
            data,
            **params,
        )
        self.assertEqual(self.template1.history.count(), old_version_count + 1)
        new_version = self.template1.history.order_by("-history_date").first()
        new_path = os.path.join(settings.MEDIA_ROOT, new_version.template_file)
        with open(new_path, "rb") as fp:
            contents = fp.read()
        self.assertEqual(contents, b"Ny version")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.headers["Location"],
            reverse("forsendelsesportal:template_detail", kwargs=params),
        )


class TemplateDownloadViewTest(
    TemplateTestMixin, ViewTestMixin, ParametrizedTestCase, TestCase
):
    view_class = TemplateDownloadView

    def test_download_current(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_get(
            None,
            reverse("forsendelsesportal:template_download", kwargs=params),
            kwargs=params,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, FileResponse)
        self.assertEqual(
            response.headers["Content-Type"], "application/vnd.oasis.opendocument.text"
        )
        with self.template1.template_file.open() as fp:
            known_contents = fp.read()

        downloaded_contents = next(response.streaming_content)
        self.assertEqual(downloaded_contents, known_contents)

    def test_download_version(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_get(
            None,
            reverse("forsendelsesportal:template_download", kwargs=params)
            + "?version=1",
            kwargs=params,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, FileResponse)
        self.assertEqual(
            response.headers["Content-Type"], "application/vnd.oasis.opendocument.text"
        )
        with open(
            os.path.join(
                settings.MEDIA_ROOT,
                self.template1.history.order_by("history_date")[0].template_file,
            ),
            "rb",
        ) as fp:
            known_contents = fp.read()

        downloaded_contents = next(response.streaming_content)
        self.assertEqual(downloaded_contents, known_contents)

    @parametrize("version", [("0",), ("-1",), ("1000",), ("foo",)])
    def test_download_version_fail_index(self, version):
        params = {"pk": self.template1.pk}

        view, response = self.request_get(
            None,
            reverse("forsendelsesportal:template_download", kwargs=params),
            query={"version": version},
            kwargs=params,
        )
        self.assertEqual(response.status_code, 400)


@override_settings(FIXTURES_FOLDER=TestCase.resources_dir)
class TemplateRenderFormViewTest(ViewTestMixin, TemplateTestMixin, TestCase):
    view_class = TemplateRenderFormView
    #
    # @classmethod
    # def setUpTestData(cls):
    #     super().setUpTestData()
    #     with open(os.path.join(cls.resources_dir, "template.odt"), "rb") as fp:
    #         cls.template = Template.objects.create(
    #             type=DocumentType.FINAL_SETTLEMENT,
    #             template_file=SimpleUploadedFile(
    #                 "template.odt",
    #                 fp.read()
    #             )
    #         )

    def test_get(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_get(
            None,
            reverse("forsendelsesportal:template_render_form", kwargs=params),
            kwargs=params,
        )
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")
        pdf_container = soup.find(id="pdf-container")
        self.assertIsNotNone(pdf_container)
        self.assertEqual(
            pdf_container.text.strip(),
            "Udfyld formularen for at se en renderet skabelon",
        )

    def test_post(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_post(
            None,
            reverse("forsendelsesportal:template_render_form", kwargs=params),
            data={"name": "Lars"},
            **params,
        )
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")
        pdf_iframe = soup.find(id="pdf-iframe")
        self.assertIsNotNone(pdf_iframe)
        self.assertEqual(
            pdf_iframe.attrs["src"],
            reverse("forsendelsesportal:template_render", kwargs=params) + "?name=Lars",
        )


@override_settings(FIXTURES_FOLDER=TestCase.resources_dir)
class TemplateRenderOutputViewTest(ViewTestMixin, TemplateTestMixin, TestCase):
    view_class = TemplateRenderOutputView

    def test_get(self):
        params = {"pk": self.template1.pk}
        with patch.object(Template, "render") as mock_render:
            temp_dir = TemporaryDirectory()
            temp_filename = "test.pdf"
            temp_fullpath = os.path.join(temp_dir.name, temp_filename)
            with open(temp_fullpath, "wb") as fp:
                fp.write(b"Rendered output")
            mock_render.return_value = (temp_dir, {"default": temp_fullpath})
            view, response = self.request_get(
                None,
                reverse("forsendelsesportal:template_render", kwargs=params)
                + "?name=Lars",
                kwargs=params,
            )
            expected = {
                field.name: "" if field.type in (str, bool) else None
                for field in dataclasses.fields(EskatReportF4)
            }
            expected.update({"eskat": "", "name": "Lars"})
            mock_render.assert_called_once_with({"default": expected}, version=None)
            self.assertFalse(os.path.exists(temp_dir.name))
            self.assertEqual(list(response)[0], b"Rendered output")


@override_settings(FIXTURES_FOLDER=TestCase.resources_dir)
class TemplateRenderPresetViewTest(ViewTestMixin, TemplateTestMixin, TestCase):
    view_class = TemplateRenderPresetView

    def test_get(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_post(
            None,
            reverse("forsendelsesportal:template_preset", kwargs=params),
            {"eskat": "0000000001"},
            **params,
        )
        self.assertTrue(isinstance(response, JsonResponse))
        data = json.loads(response.content)
        self.assertEqual(
            data,
            {
                "cpr": "0000000001",
                "tax_year": 2022,
                "personal_deduction": "48000.0",
                "use_deduction": "10000",
                "business_share_result": "0.0",
                "old_debt_plus_interest": "0.0",
                "gross_without_catchsale": "0.0",
                "gross_with_catchsale": "0.0",
                "emp_name": "Nukissiorfiit",
                "emp_department": "001",
                "emp_department_full_name": "Nukissiorfiit",
                "deduction_per_day": "159.0",
                "deduction_per_week": "1115.0",
                "deduction_per_month": "4833.0",
                "free_card_amount": "100.0",
                "tax_percent": 42,
                "catchsale_percent": 0,
                "sent_to_employer": True,
                "valid_date": "2022-01-01T00:00:00",
                "registration_date": "2022-01-01T00:00:00",
            },
        )

    def test_get_empty(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_post(
            None,
            reverse("forsendelsesportal:template_preset", kwargs=params),
            {"eskat": ""},
            **params,
        )
        self.assertTrue(isinstance(response, JsonResponse))
        data = json.loads(response.content)
        self.assertEqual(data, {})
