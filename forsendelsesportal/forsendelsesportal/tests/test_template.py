import json
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup, Tag
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import FileResponse
from django.http.response import HttpResponse, JsonResponse
from django.test import override_settings
from django.urls import reverse
from django.utils.formats import localize
from django.utils.timezone import get_default_timezone
from unittest_parametrize import ParametrizedTestCase, parametrize

from forsendelsesportal.clients import DafoClient, EskatClient
from forsendelsesportal.exceptions import MessageException
from forsendelsesportal.models import Template
from forsendelsesportal.tests.base import (
    TemplateTestMixin,
    TestCase,
    ViewTestMixin,
)
from forsendelsesportal.views import (
    TemplateCreateView,
    TemplateDetailView,
    TemplateDownloadView,
    TemplateGuideView,
    TemplateListView,
    TemplateRenderFormView,
    TemplateRenderOutputView,
    TemplateRenderPresetView,
)


class TemplateModelTest(TemplateTestMixin, TestCase):
    def test_full_path(self):
        self.assertTrue(
            str(self.template1.full_path()).startswith(
                "/tmp/storage-test/message_templates/TC/",
            ),
            str(self.template1.full_path()),
        )
        self.assertTrue(
            str(self.template1.full_path()).endswith(
                ".odt",
            ),
            str(self.template1.full_path()),
        )


class TemplateListViewTest(TemplateTestMixin, ViewTestMixin, TestCase):
    view_class = TemplateListView

    def test_list(self):
        view, response = self.request_get(
            self.admin_user, reverse("forsendelsesportal:template_list")
        )
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")
        html_table = soup.find("table")
        table_data = self.html_table_to_list(html_table)
        self.assertEqual(
            table_data,
            [
                [["Dokumenttype"], ["Versioner"], ["Handlinger"]],
                [["Forskudsskema - F1"], ["1"], ["Åbn"]],
                [["Informationsbrev"], ["1"], ["Åbn"]],
                [["Selvangivelse"], ["1"], ["Åbn"]],
                [["Skattekort - F4"], ["3"], ["Åbn"]],
                [["Årsopgørelse"], ["1"], ["Åbn"]],
            ],
        )


class TemplateCreateViewTest(ViewTestMixin, TestCase):
    view_class = TemplateCreateView

    def test_render(self):
        view, response = self.request_get(
            self.admin_user,
            reverse("forsendelsesportal:template_create"),
        )
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")
        type_select = soup.find(id="id_type")
        child_values = [
            option.attrs["value"]
            for option in type_select.children
            if isinstance(option, Tag)
        ]
        self.assertEqual(child_values, ["SC", "AR", "LC", "IL", "TR", "TC", "FS"])

    def test_submit(self):
        template_count = Template.objects.count()
        view, response = self.request_post(
            self.admin_user,
            reverse("forsendelsesportal:template_create"),
            {
                "type": "IL",
                "template_file": SimpleUploadedFile(
                    name="new.odt",
                    content=b"TestSkabelon",
                    content_type="application/vnd.oasis.opendocument.text",
                ),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Template.objects.count(), template_count + 1)
        created_template: Template = Template.objects.get(type="IL")
        self.assertEqual(created_template.template_file.readlines(), [b"TestSkabelon"])


class TemplateDetailViewTest(TemplateTestMixin, ViewTestMixin, TestCase):
    view_class = TemplateDetailView

    def test_view(self):
        with patch.object(
            Template, "get_document_fields", return_value={"tax_year": "2026"}
        ):
            params = {"pk": self.template1.pk}
            view, response = self.request_get(
                self.admin_user,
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
                for date in self.template1.history.order_by(
                    "-history_date"
                ).values_list("history_date", flat=True)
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
        with patch("forsendelsesportal.views.logger.info") as mock_log:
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
                self.admin_user,
                reverse("forsendelsesportal:template_detail", kwargs=params),
                data,
                **params,
            )
            self.template1.refresh_from_db()
            self.assertEqual(self.template1.version_count, old_version_count + 1)
            new_version = self.template1.history.order_by("-history_date").first()
            new_path = Path(settings.MEDIA_ROOT) / new_version.template_file
            contents = new_path.read_bytes()
            self.assertEqual(contents, b"Ny version")
            self.assertEqual(response.status_code, 302)
            self.assertEqual(
                response.headers["Location"],
                reverse("forsendelsesportal:template_detail", kwargs=params),
            )
            mock_log.assert_called_with(
                f"User 'admin' updated template {self.template1.pk} "
                f"({self.template1.document_type.label}) to version "
                f"{old_version_count + 1} (file {settings.MEDIA_ROOT}/"
                f"{self.template1.template_file.name})"
            )


class TemplateDownloadViewTest(
    TemplateTestMixin, ViewTestMixin, ParametrizedTestCase, TestCase
):
    view_class = TemplateDownloadView

    def test_download_current(self):
        with patch("forsendelsesportal.views.logger.info") as mock_log:
            params = {"pk": self.template1.pk}
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:template_download", kwargs=params),
                kwargs=params,
            )
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(response, FileResponse)
            self.assertEqual(
                response.headers["Content-Type"],
                "application/vnd.oasis.opendocument.text",
            )
            with self.template1.template_file.open() as fp:
                known_contents = fp.read()

            downloaded_contents = response.getvalue()
            self.assertEqual(downloaded_contents, known_contents)

            mock_log.assert_called_with(
                f"User 'admin' downloaded template {self.template1.pk} "
                f"({self.template1.document_type.label}) version 3 "
                f"(file {settings.MEDIA_ROOT}/{self.template1.template_file.name})"
            )

    def test_download_version(self):
        with patch("forsendelsesportal.views.logger.info") as mock_log:
            params = {"pk": self.template1.pk}
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:template_download", kwargs=params)
                + "?version=1",
                kwargs=params,
            )
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(response, FileResponse)
            self.assertEqual(
                response.headers["Content-Type"],
                "application/vnd.oasis.opendocument.text",
            )
            template_path = (
                Path(settings.MEDIA_ROOT)
                / self.template1.history.order_by("history_date")[0].template_file
            )
            known_contents = template_path.read_bytes()
            downloaded_contents = response.getvalue()
            self.assertEqual(downloaded_contents, known_contents)
            mock_log.assert_called_with(
                f"User 'admin' downloaded template {self.template1.pk} "
                f"({self.template1.document_type.label}) version 1 "
                f"(file {settings.MEDIA_ROOT}/{self.template1.template_file.name})"
            )

    @parametrize("version", [("0",), ("-1",), ("1000",), ("foo",)])
    def test_download_version_fail_index(self, version):
        with patch("forsendelsesportal.views.logger.info") as mock_log:
            params = {"pk": self.template1.pk}

            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:template_download", kwargs=params),
                query={"version": version},
                kwargs=params,
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.content, b"Invalid version number")
            mock_log.assert_called_with(
                f"User 'admin' attempted to downloaded template {self.template1.pk} "
                f"({self.template1.document_type.label}) version {version}, "
                f"but no such version exists"
            )


@override_settings(FIXTURES_FOLDER=TestCase.resources_dir)
class TemplateRenderFormViewTest(ViewTestMixin, TemplateTestMixin, TestCase):
    view_class = TemplateRenderFormView

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.template1.template_file.save(
            "template.odt", BytesIO(cls.testresource_data())
        )

    def test_get(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_get(
            self.admin_user,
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
            self.admin_user,
            reverse("forsendelsesportal:template_render_form", kwargs=params),
            data={"cpr": "0000000001", "name": "Tester", "amount": 100},
            **params,
        )
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")
        pdf_iframe = soup.find(id="pdf-iframe")
        self.assertIsNotNone(pdf_iframe, response.content)
        self.assertEqual(
            pdf_iframe.attrs["src"],
            reverse("forsendelsesportal:template_render", kwargs=params)
            + "?name=Tester&amount=100&cpr=0000000001",
        )

    def test_post_version(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_post(
            self.admin_user,
            reverse("forsendelsesportal:template_render_form", kwargs=params)
            + "?version=1",
            data={"cpr": "0000000001", "name": "Tester", "amount": 100},
            **params,
        )
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")
        pdf_iframe = soup.find(id="pdf-iframe")
        self.assertIsNotNone(pdf_iframe, response.content)
        self.assertEqual(
            pdf_iframe.attrs["src"],
            reverse("forsendelsesportal:template_render", kwargs=params)
            + "?name=Tester&amount=100&cpr=0000000001&version=1",
        )


@override_settings(FIXTURES_FOLDER=TestCase.resources_dir)
class TemplateRenderOutputViewTest(ViewTestMixin, TemplateTestMixin, TestCase):
    view_class = TemplateRenderOutputView

    def test_get(self):
        self.template1.template_file.save(
            "template.odt", BytesIO(self.testresource_data())
        )
        params = {"pk": self.template1.pk}
        with patch.object(Template, "render") as mock_render:
            temp_dir = TemporaryDirectory()
            temp_path = Path(temp_dir.name)
            temp_fullpath = temp_path / "test.pdf"
            temp_fullpath.write_bytes(b"Rendered output")
            mock_render.return_value = (Path(temp_dir.name), {"default": temp_fullpath})
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:template_render", kwargs=params)
                + "?name=Tester&amount=100&cpr=0000000001",
                kwargs=params,
            )
            self.assertEqual(type(response), FileResponse)
            mock_render.assert_called_once_with(
                {
                    "default": {
                        "name": "Tester",
                        "amount": Decimal("100"),
                        "cpr": "0000000001",
                        "smart": "",
                        "generated_date": None,
                    }
                },
                version=None,
            )

    def test_get_by_recipient_id(self):
        self.template1.template_file.save(
            "template.odt", BytesIO(self.testresource_data())
        )
        mock_data = MagicMock()
        mock_data.to_dict.return_value = {
            "cpr": "0000000001",
            "name": "Tester",
            "smart": True,
            "country_code": "GL",
            "amount": Decimal("1234.56"),
        }
        with (
            patch.object(Template, "render") as mock_render,
            patch.object(DafoClient, "fetch", return_value=mock_data),
            patch.object(EskatClient, "fetch", return_value=mock_data),
        ):
            temp_dir = TemporaryDirectory()
            temp_path = Path(temp_dir.name)
            temp_fullpath = temp_path / "test.pdf"
            temp_fullpath.write_bytes(b"Rendered output")
            mock_render.return_value = (Path(temp_dir.name), {"default": temp_fullpath})

            params = {"pk": self.template1.pk}
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:template_render", kwargs=params)
                + "?tax_year=2026&recipient_id=0000000001&amount=7890.00",
                kwargs=params,
            )
            self.assertEqual(type(response), FileResponse)
            mock_render.assert_called_once_with(
                {
                    "default": {
                        "tax_year": 2026,
                        "cpr": "0000000001",
                        "name": "Tester",
                        "smart": True,
                        "country_code": "GL",
                        "amount": Decimal("7890.00"),
                        "generated_date": date.today(),
                    }
                },
                version=None,
            )

    def test_error(self):
        self.template1.template_file.save(
            "template.odt", BytesIO(self.testresource_data())
        )
        params = {"pk": self.template1.pk}
        with patch.object(
            Template, "render", side_effect=MessageException("TestException")
        ):
            temp_dir = TemporaryDirectory()
            temp_path = Path(temp_dir.name)
            temp_fullpath = temp_path / "test.pdf"
            temp_fullpath.write_bytes(b"Rendered output")
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:template_render", kwargs=params)
                + "?name=Tester&amount=100&cpr=0000000001",
                kwargs=params,
            )
            self.assertEqual(type(response), HttpResponse)
            self.assertEqual(response.headers["Content-Type"], "text/plain")
            self.assertEqual(response.getvalue(), b"TestException")


@override_settings(FIXTURES_FOLDER=TestCase.resources_dir)
class TemplateRenderPresetViewTest(ViewTestMixin, TemplateTestMixin, TestCase):
    view_class = TemplateRenderPresetView
    maxDiff = None

    def test_get(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_post(
            self.admin_user,
            reverse("forsendelsesportal:template_preset", kwargs=params),
            {"cpr": "0000000001"},
            **params,
        )
        self.assertTrue(isinstance(response, JsonResponse))
        data = json.loads(response.content)
        self.assertEqual(
            data,
            {
                "cpr": "0000000001",
                "cpr_dashed": "000000-0001",
                "tax_year": 2026,
                "personal_deduction": "10000.00",
                "used_deduct_before_valid_date": "10000.00",
                "business_share_result": "10000.00",
                "old_debt_plus_interest": "10000.00",
                "gross_without_catchsale": "10000.00",
                "gross_with_catchsale": "10000.00",
                "emp_name": "Nukissiorfiit",
                "emp_department": "001",
                "emp_department_full_name": "Nukissiorfiit",
                "deduction_per_day": "10000.00",
                "deduction_per_week": "10000.00",
                "deduction_per_month": "10000.00",
                "free_card_amount": "10000.00",
                "tax_percent": 10000,
                "catchsale_percent": 10000,
                "sent_to_employer": False,
                "valid_date": "15. september 2026",
                "registration_date": "15. september 2026",
                "full_name": "Test Testersen",
                "full_address": "Testvej 1",
                "address_lines": "Testvej 1\n1234  Testby",
                "postcode": "1234",
                "municipality_code": 123,
                "municipality_name": "Testby",
                "municipality_number": 12,
                "municipality_short_name": "Test",
                "expect_a_income": True,
                "old_debt": "10000.00",
                "capital_income": "10000.00",
                "education_support_income": "10000.00",
                "care_fee_income": "10000.00",
                "other_b_income": "10000.00",
                "capital_deduction": "10000.00",
                "esu_bsu_deduction": "10000.00",
                "esu_deduction": "10000.00",
                "bsu_deduction": "10000.00",
                "union_deduction": "10000.00",
                "pension_payment_income": "10000.00",
                "care_fee_deduction": "10000.00",
                "other_deduction": "10000.00",
                "deduction_before_catch": "10000.00",
                "assessment_deduction": "10000.00",
                "total_deduction": "10000.00",
                "a_tax_deduction": "10000.00",
                "business_turnover": "10000.00",
                "catchsale_factory_income": "10000.00",
                "catchsale_market_income": "10000.00",
                "goods_consumption": "10000.00",
                "operating_costs_catchsale": "10000.00",
                "operating_expenses_own_company": "10000.00",
                "tax_depreciation": "10000.00",
                "business_interests": "10000.00",
                "business_interest_income": "10000.00",
                "business_interest_deduction": "10000.00",
                "extraordinary_postings": "10000.00",
                "extraordinary_income": "10000.00",
                "extraordinary_deduction": "10000.00",
                "share_business_amount": "10000.00",
                "b_tax": "0.00",
                "tax_year_minus_1": 2025,
                "tax_year_minus_2": 2024,
                "deduction_per_2_weeks": "20000.00",
                "first_name": "Test",
                "last_name": "Testersen",
                "address": "Testvej 1",
                "post_code": 1234,
                "city": "Testby",
                "country_code": "TEST",
            },
        )

    def test_get_empty(self):
        params = {"pk": self.template1.pk}
        view, response = self.request_post(
            self.admin_user,
            reverse("forsendelsesportal:template_preset", kwargs=params),
            {"eskat": ""},
            **params,
        )
        self.assertTrue(isinstance(response, JsonResponse))
        data = json.loads(response.content)
        self.assertEqual(data, {})


class TemplateGuideViewTest(ViewTestMixin, TestCase):
    view_class = TemplateGuideView
    maxDiff = None

    def test_keys(self):
        view, response = self.request_get(
            None,
            reverse("forsendelsesportal:template_guide"),
        )
        field_name_groups = view.get_context_data()["field_name_groups"]
        self.assertEqual(
            field_name_groups[0],
            (
                "Når modtageren er en person",
                "Data fra datafordeleren",
                [
                    "address",
                    "address_lines",
                    "city",
                    "country_code",
                    "cpr",
                    "first_name",
                    "full_name",
                    "last_name",
                    "municipality_code",
                    "municipality_name",
                    "post_code",
                ],
            ),
        )
        self.assertEqual(
            field_name_groups[1],
            (
                "Når modtageren er en virksomhed",
                "Data fra datafordeleren",
                [
                    "address",
                    "city",
                    "country_code",
                    "cvr",
                    "municipality_code",
                    "municipality_name",
                    "name",
                    "post_box",
                    "post_code",
                ],
            ),
        )

        self.assertEqual(
            field_name_groups[2],
            (
                "Når skabelonen er af typen Skattekort",
                "Data fra eSkat",
                [
                    "a_tax_deduction",
                    "address_lines",
                    "assessment_deduction",
                    "b_tax",
                    "bsu_deduction",
                    "business_interest_deduction",
                    "business_interest_income",
                    "business_interests",
                    "business_share_result",
                    "business_turnover",
                    "capital_deduction",
                    "capital_income",
                    "care_fee_deduction",
                    "care_fee_income",
                    "catchsale_factory_income",
                    "catchsale_market_income",
                    "catchsale_percent",
                    "cpr",
                    "cpr_dashed",
                    "deduction_before_catch",
                    "deduction_per_2_weeks",
                    "deduction_per_day",
                    "deduction_per_month",
                    "deduction_per_week",
                    "education_support_income",
                    "emp_department",
                    "emp_department_full_name",
                    "emp_name",
                    "esu_bsu_deduction",
                    "esu_deduction",
                    "expect_a_income",
                    "extraordinary_deduction",
                    "extraordinary_income",
                    "extraordinary_postings",
                    "free_card_amount",
                    "full_address",
                    "full_name",
                    "goods_consumption",
                    "gross_with_catchsale",
                    "gross_without_catchsale",
                    "municipality_name",
                    "municipality_number",
                    "municipality_short_name",
                    "old_debt",
                    "old_debt_plus_interest",
                    "operating_costs_catchsale",
                    "operating_expenses_own_company",
                    "other_b_income",
                    "other_deduction",
                    "pension_payment_income",
                    "personal_deduction",
                    "postcode",
                    "registration_date",
                    "sent_to_employer",
                    "share_business_amount",
                    "tax_depreciation",
                    "tax_percent",
                    "tax_year",
                    "tax_year_minus_1",
                    "tax_year_minus_2",
                    "total_deduction",
                    "union_deduction",
                    "used_deduct_before_valid_date",
                    "valid_date",
                ],
            ),
        )
