import shutil
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest.mock import ANY, MagicMock, patch
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.messages import INFO
from django.core.exceptions import ValidationError
from django.core.files.base import File
from django.http import FileResponse, HttpResponseBadRequest
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from unittest_parametrize import ParametrizedTestCase, parametrize

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.exceptions import EboksSendingFailed
from forsendelsesportal.forms import DocumentCreateSingleForm
from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentBatchStatus,
    DocumentStatus,
    DocumentType,
    EboksMessage,
    Template,
)
from forsendelsesportal.tests.base import (
    DocumentBatchTestMixin,
    DocumentTestMixin,
    EskatTestMixin,
    TestCase,
    ViewTestMixin,
)
from forsendelsesportal.validation import (
    validate_cpr,
    validate_cvr,
    validate_recipient_id,
)
from forsendelsesportal.views import (
    DocumentCreateSingleView,
    DocumentDownloadView,
    DocumentListView,
    DocumentSendView,
    DocumentView,
    EboksMessageListView,
)


class DocumentModelTest(DocumentTestMixin, TestCase):

    def test_title(self):
        year = 2026
        document1 = Document(
            batch=DocumentBatch(template=Template(type=DocumentType.FINAL_SETTLEMENT)),
            tax_year=year,
        )
        self.assertEqual(document1.eboks_title, f"Slutopgørelse {year}")

        document2 = Document(
            batch=DocumentBatch(
                template=Template(type=DocumentType.ADVANCE_TAX_REGISTRATION)
            ),
            tax_year=year,
        )
        self.assertEqual(document2.eboks_title, f"Forskudsopgørelse {year}")

        document3 = Document(
            batch=DocumentBatch(
                template=Template(type=DocumentType.INFORMATION_LETTER)
            ),
            tax_year=year,
        )
        self.assertEqual(document3.eboks_title, f"Informationsbrev {year}")

        document4 = Document(
            batch=DocumentBatch(template=Template(type=DocumentType.TAX_CARD)),
            tax_year=year,
        )
        self.assertEqual(document4.eboks_title, f"Skattekort {year}")

        document5 = Document(
            batch=DocumentBatch(template=Template(type=DocumentType.TAX_RETURN)),
            tax_year=year,
        )
        self.assertEqual(document5.eboks_title, f"Returopgørelse {year}")

        document6 = Document(
            batch=DocumentBatch(
                template=Template(type=DocumentType.SECONDARY_TAX_CARD)
            ),
            tax_year=year,
        )
        self.assertEqual(document6.eboks_title, f"Bikort {year}")

        document7 = Document(
            batch=DocumentBatch(template=Template(type=DocumentType.LANDING_TAX_CARD)),
            tax_year=year,
        )
        self.assertEqual(document7.eboks_title, f"Indhandlingstrækkort {year}")

        documentA = Document(
            batch=DocumentBatch(template=Template(type="nonexisting")), tax_year=year
        )
        with self.assertRaises(ValueError) as ctx:
            documentA.eboks_title
        self.assertEqual(
            str(ctx.exception),
            "Document type 'nonexisting' is not a valid DocumentType",
        )

    def test_path(self):
        original_path = self.document1.document.path
        new_content = b"Other data"
        with TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "tmp_file"
            file_path.write_bytes(new_content)
            self.document1.set_document(file_path)
            self.document1.version += 1
            self.document1.save()
            root_path = Path(settings.MEDIA_ROOT)
            self.assertEqual(
                self.document1.path(), root_path / self.document1.document.path
            )
            self.assertEqual(
                self.document1.path(self.document1.history.count()),
                root_path / self.document1.document.path,
            )
            self.assertEqual(self.document1.path(1), root_path / original_path)

    def test_status_object(self):
        self.assertEqual(
            self.document1.status_object.label, DocumentStatus.GENERATED.label
        )

    def test_latest_generated(self):
        self.assertEqual(
            self.document1.latest_generated,
            self.document1.history.order_by("-history_date").first().history_date,
        )

    def test_send_document_onlychild(self):
        def mock_send(self, client):
            self.status = DocumentStatus.SENT
            self.document.update_from_eboksmessage(self)

        with patch.object(EboksMessage, "send", new=mock_send):
            self.document1.send()
            self.assertEqual(self.document1.status, DocumentStatus.SENT)
            self.assertEqual(self.documentbatch1.status, DocumentBatchStatus.SENT)

    def test_send_document_with_siblings(self):
        def mock_send(self, client):
            self.status = DocumentStatus.SENT

        with patch.object(EboksMessage, "send", new=mock_send):
            document2 = Document.objects.create(
                batch=self.documentbatch1,
                tax_year=self.document1.tax_year,
                recipient_id=self.document1.recipient_id,
            )
            document2.send()
            self.assertEqual(document2.status, DocumentStatus.SENT)
            self.assertEqual(self.documentbatch1.status, DocumentBatchStatus.GENERATING)

    def test_this_version_sent(self):
        self.assertFalse(self.document1.this_version_sent)
        for status in (
            DocumentStatus.SENDING,
            DocumentStatus.SENT,
            DocumentStatus.PRINT_QUEUED,
            DocumentStatus.PRINTED,
        ):
            self.document1.save_status(status)
            self.assertTrue(self.document1.this_version_sent)

    def test_prior_version_sent(self):
        document2 = Document.objects.create(
            batch=DocumentBatch.objects.create(
                template=self.template1,
                template_version=self.template1.version_count,
            ),
            tax_year=self.document1.tax_year,
            recipient_id=self.document1.recipient_id,
            status=DocumentStatus.GENERATED,
            version=self.document1.version + 1,
        )
        self.assertFalse(document2.prior_version_sent)
        self.document1.save_status(DocumentStatus.SENT)
        self.assertTrue(self.document1.this_version_sent)
        self.assertTrue(document2.prior_version_sent)

    def test_create_brand_new(self):
        new_content = b"Other data"
        with TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "tmp_file"
            file_path.write_bytes(new_content)
            document = Document.create(
                self.documentbatch1,
                self.template1.pk,
                "0000000002",
                2026,
                datetime(2026, 10, 1, 12, 15, 0, tzinfo=timezone.utc),
                file_path,
                None,
                False,
            )
            self.assertEqual(document.batch, self.documentbatch1)
            self.assertEqual(document.version, 1)
            self.assertEqual(document.recipient_id, "0000000002")

    def test_create_new_version_of_existing(self):
        new_content = b"Other data"
        with TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "tmp_file"
            file_path.write_bytes(new_content)
            document = Document.create(
                self.documentbatch1.pk,
                None,
                self.document1.recipient_id,
                2026,
                datetime(2026, 10, 1, 12, 15, 0, tzinfo=timezone.utc),
                file_path,
                None,
                False,
            )
            self.assertEqual(document.batch, self.documentbatch1)
            self.assertEqual(document.version, self.document1.version + 1)
            self.assertEqual(document.recipient_id, self.document1.recipient_id)

    def test_delete(self):
        root = Path(settings.MEDIA_ROOT)
        tmp_file1 = root / "test1.pdf"
        tmp_file1.write_bytes(b"testtest")
        tmp_file2 = root / "test2.pdf"
        tmp_file2.write_bytes(b"testtest")
        try:
            self.document1.set_document(tmp_file1)
            self.document1.save()
            self.document1.set_document(tmp_file2)
            self.document1.save()
            self.assertEqual(self.document1.history.count(), 3)
            qs = self.document1.history.all()
            path0 = root / self.document1.document.path
            path1 = root / qs[0].document
            path2 = root / qs[1].document
            path3 = root / qs[2].document
            self.assertEqual(path0, path1)
            path3.unlink()
            self.assertTrue(path1.is_file())
            self.assertTrue(path2.is_file())
            self.assertFalse(path3.is_file())
            self.assertTrue(path0.is_file())
            self.document1.delete()
            self.assertFalse(path1.is_file())
            self.assertFalse(path2.is_file())
            self.assertFalse(path3.is_file())
            self.assertFalse(path0.is_file())
        finally:
            tmp_file1.unlink()
            tmp_file2.unlink()


class DocumentListTest(ViewTestMixin, DocumentTestMixin, TestCase):
    view_class = DocumentListView

    def test_access_reader(self):
        view, response = self.request_get(
            self.reader_user, reverse("forsendelsesportal:document_list")
        )
        self.assertEqual(response.status_code, 200)

    def test_access_caseworker(self):
        view, response = self.request_get(
            self.caseworker_user, reverse("forsendelsesportal:document_list")
        )
        self.assertEqual(response.status_code, 403)

    def test_access_editor(self):
        view, response = self.request_get(
            self.editor_user, reverse("forsendelsesportal:document_list")
        )
        self.assertEqual(response.status_code, 200)

    def test_access_administrator(self):
        view, response = self.request_get(
            self.administrator_user, reverse("forsendelsesportal:document_list")
        )
        self.assertEqual(response.status_code, 200)

    def test_queryset(self):
        view: DocumentListView
        view, response = self.request_get(
            self.admin_user, reverse("forsendelsesportal:document_list")
        )
        data = view.get_table_data()
        self.assertEqual(data.count(), 1)
        document = data.first()
        self.assertEqual(document.pk, self.document1.pk)
        self.assertIsInstance(document, Document)
        self.assertTrue(hasattr(document, "eboks_message_count"))
        self.assertEqual(document.eboks_message_count, 0)

    def test_queryset_with_messages(self):
        with patch.object(EboksMessage, "send") as mock_send:
            self.document1.send()
            mock_send.assert_called()
            view: DocumentListView
            view, response = self.request_get(
                self.admin_user, reverse("forsendelsesportal:document_list")
            )
            data = view.get_table_data()
            document = data.first()
            self.assertTrue(hasattr(document, "eboks_message_count"))
            self.assertEqual(document.eboks_message_count, 1)

    def test_filter(self):
        template_type = self.document1.template.type
        expect_no_results = {
            "batch": (self.document1.batch_id - 1, self.document1.batch_id + 1),
            "template_type": filter(lambda t: t != template_type, DocumentType),
            "tax_year": (self.document1.tax_year - 1, self.document1.tax_year + 1),
            "recipient_id": (str(int(self.document1.recipient_id) + 1).zfill(10),),
        }
        for key, values in expect_no_results.items():
            for value in values:
                view: DocumentListView
                view, response = self.request_get(
                    self.admin_user,
                    reverse("forsendelsesportal:document_list")
                    + "?"
                    + urlencode({key: value}),
                )
                data = view.get_table_data()
                self.assertEqual(data.count(), 0)

        expect_result = {
            "batch": self.document1.batch_id,
            "template_type": template_type,
            "tax_year": self.document1.tax_year,
            "recipient_id": self.document1.recipient_id,
        }
        for key, value in expect_result.items():
            view: DocumentListView
            view, response = self.request_get(
                self.admin_user,
                reverse("forsendelsesportal:document_list")
                + "?"
                + urlencode({key: value}),
            )
            data = view.get_table_data()
            self.assertEqual(data.count(), 1)
        view, response = self.request_get(
            self.admin_user,
            reverse("forsendelsesportal:document_list")
            + "?"
            + urlencode(expect_result),
        )
        data = view.get_table_data()
        self.assertEqual(data.count(), 1)


class DocumentViewTest(DocumentTestMixin, ViewTestMixin, TestCase):
    view_class = DocumentView

    def view_get(self, user):
        params = {"pk": self.document1.pk}
        return self.request_get(
            user,
            reverse("forsendelsesportal:document_view", kwargs=params),
            kwargs=params,
        )

    def test_view_document(self):
        view, response = self.view_get(self.admin_user)
        context = view.get_context_data()
        self.assertEqual(context["object"], self.document1)

    def test_access_reader(self):
        view, response = self.view_get(self.reader_user)
        self.assertEqual(response.status_code, 200)

    def test_access_caseworker(self):
        view, response = self.view_get(self.caseworker_user)
        self.assertEqual(response.status_code, 200)

    def test_access_editor(self):
        view, response = self.view_get(self.editor_user)
        self.assertEqual(response.status_code, 200)

    def test_access_administrator(self):
        view, response = self.view_get(self.administrator_user)
        self.assertEqual(response.status_code, 200)


class DocumentDownloadViewTest(
    ViewTestMixin, DocumentTestMixin, ParametrizedTestCase, TestCase
):

    view_class = DocumentDownloadView

    def test_current_version(self):
        with patch("forsendelsesportal.views.logger.info") as mock_log:
            view, response = self.request_get(
                self.admin_user,
                reverse(
                    "forsendelsesportal:document_download",
                    kwargs={"pk": self.document1.pk},
                ),
                None,
                {"pk": self.document1.pk},
            )
            self.assertIsInstance(response, FileResponse)
            data: bytes = response.getvalue()
            self.assertEqual(data, self.document1.document.read())

            mock_log.assert_called_with(
                f"User 'admin' downloaded document {self.document1.pk} version "
                f"{self.document1.version} (file {settings.MEDIA_ROOT}/"
                f"{self.document1.document.name})"
            )

    def test_older_version(self):
        original_content = self.document1.document.read()
        new_content = b"Other data"
        with TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "tmp_file"
            file_path.write_bytes(new_content)
            self.document1.set_document(file_path)
            self.document1.version += 1
            self.document1.save()
            view, response = self.request_get(
                self.admin_user,
                reverse(
                    "forsendelsesportal:document_download",
                    kwargs={"pk": self.document1.pk},
                ),
                {"version": 1},
                {"pk": self.document1.pk},
            )
            self.assertIsInstance(response, FileResponse)
            data: bytes = response.getvalue()
            self.assertEqual(data, original_content)

            view, response = self.request_get(
                self.admin_user,
                reverse(
                    "forsendelsesportal:document_download",
                    kwargs={"pk": self.document1.pk},
                ),
                {"version": 2},
                {"pk": self.document1.pk},
            )
            self.assertIsInstance(response, FileResponse)
            data = response.getvalue()
            self.assertEqual(data, new_content)

    @parametrize("version", [(0,), (-1,), (2,), ("abc",)])
    def test_invalid_version(self, version):
        view, response = self.request_get(
            self.admin_user,
            reverse(
                "forsendelsesportal:document_download", kwargs={"pk": self.document1.pk}
            ),
            {"version": version},
            {"pk": self.document1.pk},
        )
        self.assertIsInstance(response, HttpResponseBadRequest)
        self.assertEqual(response.content, b"Invalid version number")

    def test_error_message(self):
        self.document1.error = True
        errorfile_path = Path(NamedTemporaryFile().name)
        errorfile_path.write_bytes(b"This is an error message")
        self.document1.set_errorfile(errorfile_path)
        self.document1.save()

        with patch("forsendelsesportal.views.logger.info") as mock_log:
            view, response = self.request_get(
                self.admin_user,
                reverse(
                    "forsendelsesportal:document_download",
                    kwargs={"pk": self.document1.pk},
                ),
                None,
                {"pk": self.document1.pk},
            )
            self.assertIsInstance(response, FileResponse)
            data: bytes = response.getvalue()
            self.assertEqual(data, b"This is an error message")

            mock_log.assert_called_with(
                f"User 'admin' downloaded document {self.document1.pk} version "
                f"{self.document1.version} (file {settings.MEDIA_ROOT}/"
                f"{self.document1.document.name})"
            )

    def view_get(self, user):
        params = {"pk": self.document1.pk}
        return self.request_get(
            user,
            reverse("forsendelsesportal:document_download", kwargs=params),
            kwargs=params,
        )

    def test_view_document(self):
        view, response = self.view_get(self.admin_user)
        context = view.get_context_data()
        self.assertEqual(context["object"], self.document1)

    def test_access_reader(self):
        view, response = self.view_get(self.reader_user)
        self.assertEqual(response.status_code, 200)

    def test_access_caseworker(self):
        view, response = self.view_get(self.caseworker_user)
        self.assertEqual(response.status_code, 200)

    def test_access_editor(self):
        view, response = self.view_get(self.editor_user)
        self.assertEqual(response.status_code, 200)

    def test_access_administrator(self):
        view, response = self.view_get(self.administrator_user)
        self.assertEqual(response.status_code, 200)


class DocumentSendViewTest(DocumentTestMixin, ViewTestMixin, TestCase):
    view_class = DocumentSendView

    def view_post(self, user):
        params = {"pk": self.document1.pk}
        return self.request_post(
            user,
            reverse("forsendelsesportal:document_send", kwargs=params),
            {"success_url": "/foo"},
            **params,
        )

    def test_post(self):
        with (
            patch("forsendelsesportal.views.logger.info") as mock_log,
            patch.object(Document, "send") as mock_send,
            patch.object(messages, "add_message") as mock_add_message,
        ):
            view, response = self.view_post(self.admin_user)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers["Location"], "/foo")
            mock_log.assert_called_with(
                f"User 'admin' requested document {self.document1.pk} to be sent"
            )
            mock_send.assert_called()
            mock_add_message.assert_called_with(
                ANY, INFO, _("Dokumentet blev sendt"), fail_silently=True
            )

    def test_send_fail(self):
        with (
            patch.object(
                Document, "send", side_effect=EboksSendingFailed("Test error")
            ),
        ):
            view, response = self.view_post(self.admin_user)
            self.assertEqual(response.status_code, 500)
            self.assertIsInstance(response, TemplateResponse)
            self.assertEqual(response.template_name, "common/error.html")
            self.assertEqual(
                response.context_data,
                {"error_message": "Test error", "error_title": "EboksSendingFailed"},
            )

    def test_access_reader(self):
        with (
            patch("forsendelsesportal.views.logger.info") as mock_log,
            patch.object(Document, "send") as mock_send,
        ):
            view, response = self.view_post(self.reader_user)
            self.assertEqual(response.status_code, 403)
            mock_log.assert_not_called()
            mock_send.assert_not_called()

    def test_access_caseworker(self):
        with (
            patch("forsendelsesportal.views.logger.info") as mock_log,
            patch.object(Document, "send") as mock_send,
        ):
            view, response = self.view_post(self.caseworker_user)
            self.assertEqual(response.status_code, 302)
            mock_log.assert_called_with(
                f"User 'caseworker' requested document {self.document1.pk} to be sent"
            )
            mock_send.assert_called()

    def test_access_editor(self):
        with (
            patch("forsendelsesportal.views.logger.info") as mock_log,
            patch.object(Document, "send") as mock_send,
        ):
            view, response = self.view_post(self.editor_user)
            self.assertEqual(response.status_code, 403)
            mock_log.assert_not_called()
            mock_send.assert_not_called()

    def test_access_administrator(self):
        with (
            patch("forsendelsesportal.views.logger.info") as mock_log,
            patch.object(Document, "send") as mock_send,
        ):
            view, response = self.view_post(self.administrator_user)
            self.assertEqual(response.status_code, 302)
            mock_log.assert_called_with(
                f"User 'administrator' requested "
                f"document {self.document1.pk} to be sent"
            )
            mock_send.assert_called()


class DocumentCreateSingleViewTest(
    DocumentBatchTestMixin,
    ViewTestMixin,
    EskatTestMixin,
    ParametrizedTestCase,
    TestCase,
):

    view_class = DocumentCreateSingleView

    def test_create(self):
        batch_count = DocumentBatch.objects.count()
        self.create_storage_dir()
        template_path: Path = self.resources_dir / "templates" / "template.odt"
        mock_data = MagicMock()
        mock_data.to_dict.return_value = {
            "cpr": "0000000001",
            "name": "Tester",
            "smart": True,
            "country_code": "GL",
            "amount": Decimal("1234.56"),
        }
        with (
            TemporaryDirectory(dir=settings.MEDIA_ROOT) as tmp_dir,
            patch.object(DafoClient, "fetch", return_value=mock_data),
            patch.object(EskatClient, "fetch", return_value=mock_data),
            patch("forsendelsesportal.views.logger.info") as mock_log,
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
            batch: DocumentBatch = DocumentBatch.objects.order_by("-pk").first()
            self.assertEqual(batch.document_set.count(), 1)
            document = batch.document_set.first()
            self.assertEqual(
                response.headers["Location"],
                reverse(
                    "forsendelsesportal:document_view",
                    kwargs={"pk": batch.document_set.values("pk").first()["pk"]},
                ),
            )
            mock_log.assert_called_with(
                f"User 'admin' generated new document {document.pk} from base data "
                f"(type={self.template1.type}, recipient_id=0000000001, tax_year=2026)"
            )

    def view_get(self, user):
        return self.request_get(user, reverse("forsendelsesportal:batch_create_single"))

    def test_access_reader(self):
        view, response = self.view_get(self.reader_user)
        self.assertEqual(response.status_code, 403)

    def test_access_caseworker(self):
        view, response = self.view_get(self.caseworker_user)
        self.assertEqual(response.status_code, 200)

    def test_access_editor(self):
        view, response = self.view_get(self.editor_user)
        self.assertEqual(response.status_code, 403)

    def test_access_administrator(self):
        view, response = self.view_get(self.administrator_user)
        self.assertEqual(response.status_code, 200)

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
        with (
            patch.object(
                DocumentCreateSingleForm,
                "save",
                side_effect=Exception("Test error"),
            ),
            patch("forsendelsesportal.views.logger.info") as mock_log,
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
            mock_log.assert_called_with(
                f"User 'admin' tried to generate document from base data "
                f"(type={self.template1.type}, recipient_id=0000000001, "
                f"tax_year=2026), but got exception"
            )

    def test_document_already_exists_redirect(self):

        tax_report = self.get_taxreport("0000000001", 2026)
        mock_data = MagicMock()
        mock_data.registration_date = tax_report.registration_date
        mock_data.to_dict.return_value = {
            "name": "Tester",
            "smart": True,
            "country_code": "GL",
            "amount": Decimal("1234.56"),
            "registration_date": tax_report.registration_date,
        }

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
        with (
            TemporaryDirectory(dir=settings.MEDIA_ROOT),
            patch.object(DafoClient, "fetch", return_value=mock_data),
            patch.object(EskatClient, "fetch", return_value=mock_data),
            patch("forsendelsesportal.views.logger.info") as mock_log,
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
            self.assertEqual(response.status_code, 302)
            self.assertEqual(
                response.headers["Location"],
                reverse(
                    "forsendelsesportal:document_view",
                    kwargs={"pk": document1.pk},
                ),
            )
            mock_log.assert_called_with(
                f"User 'admin' requested update of document {document1.pk} from base "
                f"data (type={self.template1.type}, recipient_id=0000000001, "
                f"tax_year=2026), but document was already up to date"
            )

    def test_document_already_exists_not_up_to_date(self):
        tax_report = self.get_taxreport("0000000001", 2026)

        # Create a preexisting document with an older timestamp
        document1 = Document.objects.create(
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
        mock_data.registration_date = tax_report.registration_date
        mock_data.to_dict.return_value = {
            "cpr": "0000000001",
            "name": "Tester",
            "smart": True,
            "country_code": "GL",
            "amount": Decimal("1234.56"),
            "registration_date": tax_report.registration_date,
        }
        with (
            TemporaryDirectory(dir=settings.MEDIA_ROOT) as tmp_dir,
            patch.object(DafoClient, "fetch", return_value=mock_data),
            patch.object(EskatClient, "fetch", return_value=mock_data),
            patch("forsendelsesportal.views.logger.info") as mock_log,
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
            document2 = (
                Document.objects.filter(
                    tax_year=2026,
                    recipient_id="0000000001",
                    batch__template__type=self.documentbatch1.template.type,
                )
                .order_by("-version")
                .first()
            )
            self.assertEqual(
                response.headers["Location"],
                reverse(
                    "forsendelsesportal:document_view", kwargs={"pk": document2.pk}
                ),
            )
            new_documents_count = Document.objects.filter(
                tax_year=2026,
                recipient_id="0000000001",
                batch__template__type=self.documentbatch1.template.type,
            ).count()
            self.assertEqual(new_documents_count - documents_count, 1)
            mock_log.assert_called_with(
                f"User 'admin' updated document {document1.pk} from base data "
                f"(type={self.template1.type}, recipient_id=0000000001, "
                f"tax_year=2026), resulting in document {document2.pk}"
            )


class EboksMessageListViewTest(ViewTestMixin, DocumentTestMixin, TestCase):
    view_class = EboksMessageListView

    def view_get(self, user):
        return self.request_get(
            user,
            reverse(
                "forsendelsesportal:document_eboks_messages",
                kwargs={"document_pk": self.document1.pk},
            ),
            None,
            {"document_pk": self.document1.pk},
        )

    def test_queryset(self):
        message1 = EboksMessage.objects.create(document=self.document1)
        EboksMessage.objects.create(document=self.document1)
        view: EboksMessageListView
        view, response = self.view_get(self.admin_user)
        data = view.get_table_data()
        self.assertEqual(data.count(), 2)
        message = data.first()
        self.assertEqual(message.pk, message1.pk)
        context = view.get_context_data()
        self.assertEqual(context["document_pk"], self.document1.pk)

    def test_access_reader(self):
        view, response = self.view_get(self.reader_user)
        self.assertEqual(response.status_code, 403)

    def test_access_caseworker(self):
        view, response = self.view_get(self.caseworker_user)
        self.assertEqual(response.status_code, 403)

    def test_access_editor(self):
        view, response = self.view_get(self.editor_user)
        self.assertEqual(response.status_code, 403)

    def test_access_administrator(self):
        view, response = self.view_get(self.administrator_user)
        self.assertEqual(response.status_code, 200)
