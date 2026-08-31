import shutil
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import File
from django.template.response import TemplateResponse
from django.urls import reverse
from unittest_parametrize import ParametrizedTestCase, parametrize

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.forms import (
    DocumentSingleBatchForm,
    validate_cpr,
    validate_cvr,
    validate_recipient_id,
)
from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentStatus,
    DocumentType,
    Template,
)
from forsendelsesportal.tests.base import (
    DocumentBatchTestMixin,
    DocumentTestMixin,
    EskatTestMixin,
    TestCase,
    ViewTestMixin,
)
from forsendelsesportal.views import (
    DocumentBatchCreateSingleView,
    DocumentBatchListView,
    DocumentBatchSendView,
    DocumentBatchView,
)


class DocumentBatchTest(DocumentBatchTestMixin, TestCase):

    def test_create_documents(self):
        with (
            patch.object(Template, "render") as mock_render,
            patch.object(Document, "set_document") as mock_set_document,
        ):
            document_count_before = Document.objects.count()

            temp_dir = TemporaryDirectory()
            temp_path = Path(temp_dir.name)
            temp_fullpath = temp_path / "test.pdf"
            temp_fullpath.write_bytes(b"Rendered output")
            mock_render.return_value = (
                temp_dir,
                {"0000000001": temp_fullpath, "0000000002": temp_fullpath},
            )

            self.documentbatch1.create_documents(
                contexts={"0000000001": {"foo": "bar"}, "0000000002": {"foo": "bat"}},
                tax_year=2026,
                version=None,
            )
            document_count_after = Document.objects.count()
            self.assertEqual(self.documentbatch1.document_set.count(), 2)
            self.assertEqual(document_count_after - document_count_before, 2)
            mock_render.assert_called_with(
                {"0000000001": {"foo": "bar"}, "0000000002": {"foo": "bat"}}, None
            )
            mock_set_document.assert_called_with(temp_fullpath)

    def test_str(self):
        self.assertEqual(
            str(self.documentbatch1),
            f"DocumentBatch {self.documentbatch1.pk} "
            f"({DocumentType.FINAL_SETTLEMENT.label})",
        )


class DocumentBatchListTest(ViewTestMixin, DocumentTestMixin, TestCase):
    view_class = DocumentBatchListView

    def test_queryset(self):
        view: DocumentBatchListView
        view, response = self.request_get(
            self.admin_user, reverse("forsendelsesportal:batch_list")
        )
        data = view.get_table_data()
        self.assertEqual(data.count(), 1)
        batch = data.first()
        self.assertEqual(batch.pk, self.documentbatch1.pk)
        self.assertIsInstance(batch, DocumentBatch)
        self.assertTrue(hasattr(batch, "document_count"))
        self.assertEqual(batch.document_count, 1)

    def test_filter(self):
        batch_template_type = self.documentbatch1.template.type
        expect_no_results = {
            "tax_year": (self.document1.tax_year - 1, self.document1.tax_year + 1),
            "template_type": filter(lambda t: t != batch_template_type, DocumentType),
        }
        for key, values in expect_no_results.items():
            for value in values:
                view: DocumentBatchListView
                view, response = self.request_get(
                    self.admin_user,
                    reverse("forsendelsesportal:batch_list")
                    + "?"
                    + urlencode({key: value}),
                )
                data = view.get_table_data()
                self.assertEqual(data.count(), 0)


class DocumentBatchCreateSingleViewTest(
    DocumentBatchTestMixin,
    ViewTestMixin,
    EskatTestMixin,
    ParametrizedTestCase,
    TestCase,
):

    view_class = DocumentBatchCreateSingleView

    def test_create(self):
        batch_count = DocumentBatch.objects.count()
        self.create_storage_dir()
        template_path: Path = self.resources_dir / "templates" / "template.odt"
        mock_data = MagicMock()
        mock_data.to_dict.return_value = {
            "name": "Tester",
            "smart": True,
            "country_code": "GL",
            "amount": Decimal("1234.56"),
        }
        with (
            TemporaryDirectory(dir=settings.MEDIA_ROOT) as tmp_dir,
            patch.object(DafoClient, "fetch", return_value=[mock_data]),
            patch.object(EskatClient, "fetch", return_value=[mock_data]),
        ):
            new_file = Path(tmp_dir) / "template.odt"
            shutil.copy(template_path, new_file)
            self.template1.template_file.name = str(new_file)
            self.template1.save()
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:batch_create_single")
                + "?"
                + urlencode(
                    {
                        "type": self.template1.type,
                        "tax_year": 2026,
                        "recipient_id": "0000000001",
                    }
                ),
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(DocumentBatch.objects.count() - batch_count, 1)
            batch = DocumentBatch.objects.order_by("-pk").first()
            self.assertEqual(
                response.headers["Location"],
                reverse("forsendelsesportal:batch_view", kwargs={"pk": batch.pk}),
            )
            self.assertEqual(batch.document_set.count(), 1)

    def test_validate_cpr_ok(self):
        validate_cpr("1234567890")

    @parametrize("cpr", (("abcd",), ("123456789",), ("abcdefghij",)))
    def test_validate_cpr_error(self, cpr):
        with self.assertRaises(ValidationError):
            validate_cpr(cpr)

    def test_validate_cvr_ok(self):
        validate_cvr("12345678")

    @parametrize("cvr", (("abcd",), ("1234567",), ("abcdefgh",), ("01234567",)))
    def test_validate_cvr_error(self, cvr):
        with self.assertRaises(ValidationError):
            validate_cvr(cvr)

    @parametrize(
        "id",
        (
            ("1234567890",),
            ("12345678",),
        ),
    )
    def test_validate_recipient_id_ok(self, id):
        validate_recipient_id(id)

    @parametrize(
        "id",
        (
            ("abcd",),
            ("123456789",),
            ("abcdefghij",),
            ("1234567",),
            ("abcdefgh",),
            ("01234567",),
        ),
    )
    def test_validate_recipient_id_error(self, id):
        with self.assertRaises(ValidationError):
            validate_recipient_id(id)

    def test_show_error(self):
        with patch.object(
            DocumentSingleBatchForm, "save", side_effect=Exception("Test error")
        ):
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:batch_create_single")
                + "?"
                + urlencode(
                    {
                        "type": self.template1.type,
                        "tax_year": 2026,
                        "recipient_id": "0000000001",
                    }
                ),
            )
            self.assertIsInstance(response, TemplateResponse)
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.context_data["error_message"], "Test error")

    def test_document_already_exists_redirect(self):

        tax_report = self.get_taxreport("0000000001", 2026)

        # Create a preexisting document with the same timestamp as mock eskat data
        document1: Document = Document.objects.create(
            status=DocumentStatus.GENERATED,
            document=File(BytesIO(b"This is a test"), name="test.pdf"),
            batch=self.documentbatch1,
            tax_year=2026,
            recipient_id="0000000001",
            eskat_registration_date=tax_report.registration_date,
        )
        # Run request. It should detect the existing document and redirect to it
        with (patch.object(EskatClient, "fetch", return_value=[tax_report]),):
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:batch_create_single")
                + "?"
                + urlencode(
                    {
                        "type": self.template1.type,
                        "tax_year": 2026,
                        "recipient_id": "0000000001",
                    }
                ),
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(
                response.headers["Location"],
                reverse(
                    "forsendelsesportal:batch_view",
                    kwargs={"pk": self.documentbatch1.pk},
                )
                + "?"
                + urlencode({"document": document1.pk}),
            )

    def test_document_already_exists_not_up_to_date(self):
        tax_report = self.get_taxreport("0000000001", 2026)

        # Create a preexisting document with an older timestamp
        Document.objects.create(
            status=DocumentStatus.GENERATED,
            document=File(BytesIO(b"This is a test"), name="test.pdf"),
            batch=self.documentbatch1,
            tax_year=2026,
            recipient_id="0000000001",
            eskat_registration_date=tax_report.registration_date - timedelta(days=1),
        )

        # Prepare template rendering
        documents_count = Document.objects.filter(
            tax_year=2026,
            recipient_id="0000000001",
            batch__template__type=self.documentbatch1.template.type,
        ).count()
        batch_count = DocumentBatch.objects.count()
        self.create_storage_dir()
        template_path: Path = self.resources_dir / "templates" / "template.odt"
        mock_data = MagicMock()
        mock_data.to_dict.return_value = {
            "name": "Tester",
            "smart": True,
            "country_code": "GL",
            "amount": Decimal("1234.56"),
        }
        with (
            TemporaryDirectory(dir=settings.MEDIA_ROOT) as tmp_dir,
            patch.object(DafoClient, "fetch", return_value=[mock_data]),
            patch.object(EskatClient, "fetch", return_value=[tax_report]),
        ):
            new_file = Path(tmp_dir) / "template.odt"
            shutil.copy(template_path, new_file)
            self.template1.template_file.name = str(new_file)
            self.template1.save()

            # Run request. It should detect but ignore the existing document
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:batch_create_single")
                + "?"
                + urlencode(
                    {
                        "type": self.template1.type,
                        "tax_year": 2026,
                        "recipient_id": "0000000001",
                    }
                ),
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(DocumentBatch.objects.count() - batch_count, 1)
            batch = DocumentBatch.objects.order_by("-pk").first()
            self.assertEqual(
                response.headers["Location"],
                reverse("forsendelsesportal:batch_view", kwargs={"pk": batch.pk}),
            )
            self.assertEqual(batch.document_set.count(), 1)
            new_documents_count = Document.objects.filter(
                tax_year=2026,
                recipient_id="0000000001",
                batch__template__type=self.documentbatch1.template.type,
            ).count()
            self.assertEqual(new_documents_count - documents_count, 1)


class DocumentBatchViewTest(DocumentTestMixin, ViewTestMixin, TestCase):
    view_class = DocumentBatchView

    def test_get_context(self):
        params = {"pk": self.documentbatch1.pk}
        view, response = self.request_get(
            self.admin_user,
            reverse("forsendelsesportal:batch_view", kwargs=params),
            kwargs=params,
        )
        context = view.get_context_data()
        self.assertEqual(context["object"], self.documentbatch1)
        self.assertEqual(context["first_document"], self.document1)
        self.assertEqual(context["document_count"], 1)
        self.assertEqual(
            context["send_url"],
            reverse(
                "forsendelsesportal:batch_send", kwargs={"pk": self.documentbatch1.pk}
            ),
        )

    def test_get_context_specific_document(self):
        params = {"pk": self.documentbatch1.pk}
        view, response = self.request_get(
            self.admin_user,
            reverse("forsendelsesportal:batch_view", kwargs=params)
            + "?"
            + urlencode({"document": self.document1.pk}),
            kwargs=params,
        )
        context = view.get_context_data()
        self.assertEqual(context["object"], self.documentbatch1)
        self.assertEqual(context["first_document"], self.document1)
        self.assertEqual(context["document_count"], 1)
        self.assertEqual(
            context["send_url"],
            reverse(
                "forsendelsesportal:document_send", kwargs={"pk": self.document1.pk}
            ),
        )


class DocumentBatchSendViewTest(DocumentTestMixin, ViewTestMixin, TestCase):
    view_class = DocumentBatchSendView

    def test_post(self):
        params = {"pk": self.documentbatch1.pk}
        with patch.object(Document, "send") as mock_send:
            view, response = self.request_post(
                self.admin_user,
                reverse("forsendelsesportal:batch_send", kwargs=params),
                {"success_url": "/foobar"},
                **params,
            )
            mock_send.assert_called()
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers["Location"], "/foobar")
