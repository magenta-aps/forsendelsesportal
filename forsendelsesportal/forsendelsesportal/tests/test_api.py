import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.http import HttpRequest
from django.http.response import FileResponse, Http404
from django.test import override_settings
from django.utils import timezone
from django.utils.timezone import get_current_timezone
from freezegun import freeze_time
from login.models import User
from ninja import Status
from unittest_parametrize import ParametrizedTestCase, parametrize

from forsendelsesportal.api import (
    AddDocument,
    APIKeyAuth,
    DocumentAPI,
    DocumentQuerySchema,
    DocumentStatusSchema,
    PituAuth,
    ViewDocument,
)
from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.exceptions import (
    EboksSendingFailed,
    EskatMultipleObjectsReturned,
    NotFoundException,
)
from forsendelsesportal.models import Document, DocumentStatus, Template
from forsendelsesportal.tests.base import (
    DafoTestMixin,
    DocumentTestMixin,
    EskatTestMixin,
    TestCase,
)


@override_settings(
    ESKAT_BASE_URL="https://eskattest/eTaxCommonDataApi",
    ESKAT_USERNAME="testuser",
    ESKAT_PASSWORD="testpass",
    ESKAT_VERIFY=False,
    FIXTURES_FOLDER=TestCase.resources_dir,
)
class AuthTest(DocumentTestMixin, EskatTestMixin, ParametrizedTestCase, TestCase):

    def test_api_key_auth(self):
        user = User.objects.create(
            username="tester", api_key_hash=make_password("test1234")
        )
        auth_obj = APIKeyAuth()

        authenticated_user = auth_obj.authenticate(Mock(), None)
        self.assertIsNone(authenticated_user)

        authenticated_user = auth_obj.authenticate(Mock(), "incorrect")
        self.assertIsNone(authenticated_user)

        authenticated_user = auth_obj.authenticate(Mock(), "test1234")
        self.assertIsNotNone(authenticated_user)
        self.assertEqual(authenticated_user, user)

    def test_get_with_api_key(self):
        user: User = User.objects.create(
            username="tester", api_key_hash=make_password("test1234")
        )
        user.user_permissions.add(Permission.objects.get(codename="view_document"))
        url = "/api/document?" + urlencode(
            {
                "recipient_id": self.document1.recipient_id,
                "tax_year": self.document1.tax_year,
                "document_type": self.document1.template.type,
            }
        )
        tax_report = self.get_taxreport(
            self.document1.recipient_id, self.document1.tax_year
        )
        dummy_rendered_folder = TemporaryDirectory()
        with dummy_rendered_folder:
            dummy_rendered_path = Path(dummy_rendered_folder.name)
            dummy_rendered_pdf_path = dummy_rendered_path / "dummy.pdf"
            dummy_rendered_pdf_path.write_bytes(b"New dummydata")

            with (
                patch.object(
                    EskatClient,
                    "get_taxcard",
                    return_value=tax_report,
                ),
                patch.object(
                    Template,
                    "render",
                    return_value=(
                        dummy_rendered_path,
                        {"0000000001": dummy_rendered_pdf_path},
                    ),
                ),
            ):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 401)

                response = self.client.get(url, headers={"x-api-key": "incorrect"})
                self.assertEqual(response.status_code, 401)

                response = self.client.get(url, headers={"x-api-key": "test1234"})
                self.assertEqual(response.status_code, 200)
                self.assertIsInstance(response, FileResponse)
                self.assertEqual(response.getvalue(), b"New dummydata")

    def test_get_with_jwt_token(self):
        user = User.objects.create(username="tester")
        user.set_password("test1234")
        user.save()
        user.user_permissions.add(Permission.objects.get(codename="view_document"))
        url = "/api/document?" + urlencode(
            {
                "recipient_id": self.document1.recipient_id,
                "tax_year": self.document1.tax_year,
                "document_type": self.document1.template.type,
            }
        )
        tax_report = self.get_taxreport(
            self.document1.recipient_id, self.document1.tax_year
        )
        dummy_rendered_folder = TemporaryDirectory()
        with dummy_rendered_folder:
            dummy_rendered_path = Path(dummy_rendered_folder.name)
            dummy_rendered_pdf_path = dummy_rendered_path / "dummy.pdf"
            dummy_rendered_pdf_path.write_bytes(b"New dummydata")

            with (
                patch.object(
                    EskatClient,
                    "get_taxcard",
                    return_value=tax_report,
                ),
                patch.object(
                    Template,
                    "render",
                    return_value=(
                        dummy_rendered_path,
                        {"0000000001": dummy_rendered_pdf_path},
                    ),
                ),
            ):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 401)

                token_response = self.client.post(
                    "/api/token/pair",
                    {"username": user.username, "password": "incorrect"},
                    content_type="application/json",
                )
                self.assertEqual(token_response.status_code, 401)

                token_response = self.client.post(
                    "/api/token/pair",
                    {"username": user.username, "password": "test1234"},
                    content_type="application/json",
                )
                self.assertEqual(token_response.status_code, 200)
                token_data = json.loads(token_response.content)
                access_token = token_data["access"]
                refresh_token = token_data["refresh"]

                response = self.client.get(
                    url, headers={"Authorization": f"Bearer {access_token}"}
                )
                self.assertEqual(response.status_code, 200)
                self.assertIsInstance(response, FileResponse)
                self.assertEqual(response.getvalue(), b"New dummydata")

        dummy_rendered_folder = TemporaryDirectory()
        with dummy_rendered_folder:
            dummy_rendered_pdf_path = Path(dummy_rendered_folder.name) / "dummy.pdf"
            dummy_rendered_pdf_path.write_bytes(b"New dummydata")

            with (
                patch.object(
                    EskatClient,
                    "get_taxcard",
                    return_value=tax_report,
                ),
                patch.object(
                    Template,
                    "render",
                    return_value=(
                        dummy_rendered_folder,
                        {"0000000001": dummy_rendered_pdf_path},
                    ),
                ),
            ):
                token_response = self.client.post(
                    "/api/token/refresh",
                    {"refresh": refresh_token},
                    content_type="application/json",
                )
                self.assertEqual(token_response.status_code, 200)
                token_data = json.loads(token_response.content)
                access_token = token_data["access"]

                response = self.client.get(
                    url, headers={"Authorization": f"Bearer {access_token}"}
                )
                self.assertEqual(response.status_code, 200)
                self.assertIsInstance(response, FileResponse)
                self.assertEqual(response.getvalue(), b"New dummydata")

    def test_pitu_auth_ok(self):
        user = User.objects.create(username="tester", uxp_client="PITU:TEST")
        auth_obj = PituAuth()

        accepted_cert = (
            (self.resources_dir / "dummy_cert.crt")
            .read_text()
            .replace("-----BEGIN CERTIFICATE-----", "")
            .replace("-----END CERTIFICATE-----", "")
            .strip()
        )

        request = HttpRequest()
        request.META["HTTP_UXP_CLIENT"] = "PITU:TEST"
        request.META["HTTP_X_FORWARDED_FOR"] = "1.2.3.4"
        request.META["HTTP_X_FORWARDED_TLS_CLIENT_CERT"] = accepted_cert

        with (
            override_settings(
                PITU={**settings.PITU, "accepted_client_ips": ["1.2.3.4"]}
            ),
            patch("forsendelsesportal.api.ACCEPTED_CLIENT_CERT", accepted_cert),
        ):
            authenticated_user = auth_obj.authenticate(request)
            self.assertIsNotNone(authenticated_user)
            self.assertEqual(authenticated_user, user)

    @parametrize(
        "header",
        [
            ({"HTTP_UXP_CLIENT": "PITU:OTHER"},),
            ({"HTTP_UXP_CLIENT": None},),
            ({"HTTP_X_FORWARDED_FOR": "5.6.7.8"}),
            ({"HTTP_X_FORWARDED_FOR": None}),
            ({"HTTP_X_FORWARDED_TLS_CLIENT_CERT": "Some dummy string"}),
            ({"HTTP_X_FORWARDED_TLS_CLIENT_CERT": None}),
        ],
    )
    def test_pitu_auth_fail(self, header):
        User.objects.create(username="tester", uxp_client="PITU:TEST")
        auth_obj = PituAuth()

        accepted_cert = (
            (self.resources_dir / "dummy_cert.crt")
            .read_text()
            .replace("-----BEGIN CERTIFICATE-----", "")
            .replace("-----END CERTIFICATE-----", "")
            .strip()
        )

        request = HttpRequest()
        request.META["HTTP_UXP_CLIENT"] = "PITU:TEST"
        request.META["HTTP_X_FORWARDED_FOR"] = "1.2.3.4"
        request.META["HTTP_X_FORWARDED_TLS_CLIENT_CERT"] = accepted_cert
        request.META.update(header)

        with (
            override_settings(
                PITU={**settings.PITU, "accepted_client_ips": ["1.2.3.4"]}
            ),
            patch("forsendelsesportal.api.ACCEPTED_CLIENT_CERT", accepted_cert),
        ):
            authenticated_user = auth_obj.authenticate(request)
            self.assertIsNone(authenticated_user)

    def test_add_document_fail(self):
        user = User.objects.create(username="tester")
        permission_checker = AddDocument()
        request = HttpRequest()
        request.user = user
        self.assertFalse(permission_checker.has_permission(request, None))

    def test_add_document_success(self):
        user = User.objects.create(username="tester")
        permission_checker = AddDocument()
        user.user_permissions.add(Permission.objects.get(codename="add_document"))
        request = HttpRequest()
        request.user = user
        self.assertTrue(permission_checker.has_permission(request, None))

    def test_view_document_fail(self):
        user = User.objects.create(username="tester")
        permission_checker = ViewDocument()
        request = HttpRequest()
        request.user = user
        self.assertFalse(permission_checker.has_permission(request, None))

    def test_view_document_success(self):
        user = User.objects.create(username="tester")
        permission_checker = ViewDocument()
        user.user_permissions.add(Permission.objects.get(codename="view_document"))
        request = HttpRequest()
        request.user = user
        self.assertTrue(permission_checker.has_permission(request, None))


class DocumentQuerySchemaTest(ParametrizedTestCase, TestCase):

    @parametrize("recipient_id", [("0",), ("-1",), ("1000",), ("foo",), ("123456789")])
    def test_validation(self, recipient_id):
        with self.assertRaises(ValidationError):
            DocumentQuerySchema(
                recipient_id=recipient_id, tax_year=2026, document_type="FS"
            )


@override_settings(
    ESKAT_BASE_URL="https://eskattest/eTaxCommonDataApi",
    ESKAT_USERNAME="testuser",
    ESKAT_PASSWORD="testpass",
    ESKAT_VERIFY=False,
    FIXTURES_FOLDER=TestCase.resources_dir,
)
class DocumentGetTest(EskatTestMixin, DocumentTestMixin, TestCase):

    def test_get_not_found(self):
        api = DocumentAPI()
        with self.assertRaises(Http404):
            api.get(
                DocumentQuerySchema(
                    recipient_id="1111111111",
                    tax_year=self.document1.tax_year,
                    document_type=self.template1.type,
                )
            )
        with self.assertRaises(Http404):
            api.get(
                DocumentQuerySchema(
                    recipient_id="0000000001",
                    tax_year=2020,
                    document_type=self.template1.type,
                )
            )
        with self.assertRaises(Http404):
            api.get(
                DocumentQuerySchema(
                    recipient_id="0000000001",
                    tax_year=self.document1.tax_year,
                    document_type="TR",
                )
            )

    def test_get_with_no_update(self):
        with patch.object(Document, "update_from_data") as mock_update:
            mock_update.return_value = self.document1, False
            api = DocumentAPI()
            response = api.get(
                DocumentQuerySchema(
                    recipient_id=self.document1.recipient_id,
                    tax_year=self.document1.tax_year,
                    document_type=self.template1.type,
                )
            )
            self.assertIsInstance(response, FileResponse)
            mock_update.assert_called()
            self.assertTrue(response.as_attachment)
            self.assertEqual(response.filename, "Skattekort_0000000001_2026.pdf")

    def test_get_with_update_newer(self):
        now = timezone.now()
        # Let existing document have an old timestamp
        self.document1.eskat_registration_date = now - timedelta(days=2)
        self.document1.save(update_fields=("eskat_registration_date",))
        # Let eskat mock return a newer timestamp
        tax_report = self.get_taxreport("0000000001", 2026)
        tax_report._registration_date = now - timedelta(days=1)

        dummy_rendered_folder = TemporaryDirectory()
        with dummy_rendered_folder:
            dummy_rendered_path = Path(dummy_rendered_folder.name)
            dummy_rendered_pdf_path = dummy_rendered_path / "dummy.pdf"
            dummy_rendered_pdf_path.write_bytes(b"New dummydata")

            with (
                patch.object(
                    EskatClient,
                    "get_taxcard",
                    return_value=tax_report,
                ) as mock_get_taxcard,
                patch.object(
                    Template,
                    "render",
                    return_value=(
                        dummy_rendered_path,
                        {"0000000001": dummy_rendered_pdf_path},
                    ),
                ),
            ):
                api = DocumentAPI()
                response = api.get(
                    DocumentQuerySchema(
                        recipient_id=self.document1.recipient_id,
                        tax_year=self.document1.tax_year,
                        document_type=self.template1.type,
                    )
                )
                mock_get_taxcard.assert_called()
                self.document1.refresh_from_db()
                self.assertIsInstance(response, FileResponse)
                self.assertTrue(response.as_attachment)
                self.assertEqual(response.filename, "Skattekort_0000000001_2026.pdf")
                self.assertEqual(response.getvalue(), b"New dummydata")
                document = self.document1.versions.order_by("-version").first()
                self.assertEqual(
                    document.eskat_registration_date, tax_report.registration_date
                )

    def test_get_with_update_not_newer(self):
        now = datetime.now()
        # Let existing document have an old timestamp
        self.document1.eskat_registration_date = now - timedelta(days=2)
        self.document1.save(update_fields=("eskat_registration_date",))
        # Let eskat mock return a newer timestamp
        tax_report = self.get_taxreport("0000000001", 2026)
        tax_report._registration_date = self.document1.eskat_registration_date.replace(
            tzinfo=None
        )
        with (
            patch.object(
                EskatClient,
                "get_taxcard",
                return_value=tax_report,
            ) as mock_get_taxcard,
            patch.object(
                Template,
                "render",
            ) as mock_render,
        ):
            api = DocumentAPI()
            response = api.get(
                DocumentQuerySchema(
                    recipient_id=self.document1.recipient_id,
                    tax_year=self.document1.tax_year,
                    document_type=self.template1.type,
                )
            )
            mock_get_taxcard.assert_called()
            mock_render.assert_not_called()
            self.document1.refresh_from_db()
            self.assertIsInstance(response, FileResponse)
            self.assertTrue(response.as_attachment)
            self.assertEqual(response.filename, "Skattekort_0000000001_2026.pdf")
            self.assertEqual(response.getvalue(), b"This is a test")
            self.assertEqual(
                self.document1.eskat_registration_date, tax_report.registration_date
            )


@override_settings(
    ESKAT_BASE_URL="https://eskattest/eTaxCommonDataApi",
    ESKAT_USERNAME="testuser",
    ESKAT_PASSWORD="testpass",
    ESKAT_VERIFY=False,
    PITU_URL="https://localhost",
)
class DocumentCreateTest(EskatTestMixin, DafoTestMixin, DocumentTestMixin, TestCase):

    @staticmethod
    def mock_send(document):
        document.status = DocumentStatus.SENT
        document.sent_time = timezone.now()
        document.save(update_fields=("status", "sent_time"))

    def test_create_existing(self):
        now = timezone.now()
        with (
            patch.object(
                EskatClient,
                "get_taxcard",
                return_value=self.get_taxreport("0000000001", 2026),
            ) as mock_get_taxcard,
            patch.object(
                DafoClient, "get_person", return_value=self.get_person("0000000001")
            ),
            patch.object(Document, "send", autospec=True) as mock_send,
            freeze_time(now),
        ):
            document_count_before = Document.objects.count()
            mock_send.side_effect = self.mock_send
            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000001",
                    tax_year=2026,
                    document_type=self.template1.type,
                )
            )

            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            self.assertEqual(
                response.value.message,
                "\n".join(
                    [
                        f"Found existing document (pk={self.document1.pk}) "
                        f"for recipient 0000000001",
                        "It was not sent previously. Sending now.",
                        f"Document sent at {now}.",
                    ]
                ),
            )
            mock_get_taxcard.assert_not_called()
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after, document_count_before)
            self.document1.refresh_from_db()
            self.assertEqual(self.document1.recipient_id, "0000000001")
            self.assertEqual(self.document1.status, DocumentStatus.SENT)

    def test_create_new(self):
        now = timezone.now()
        taxreport = self.get_taxreport("0000000002", 2026)
        person = self.get_person("0000000002")
        with (
            patch.object(
                EskatClient, "get_taxcard", return_value=taxreport
            ) as mock_get_taxcard,
            patch.object(
                DafoClient, "get_person", return_value=person
            ) as mock_get_person,
            patch.object(Document, "send", autospec=True) as mock_send,
            patch.object(Template, "render") as mock_render,
            freeze_time(now),
        ):
            document_count_before = Document.objects.count()
            mock_send.side_effect = self.mock_send

            temp_dir = TemporaryDirectory()
            temp_path = Path(temp_dir.name)
            temp_fullpath = temp_path / "test.pdf"
            temp_fullpath.write_bytes(b"Rendered output")
            mock_render.return_value = (temp_path, {"0000000002": temp_fullpath})

            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000002",
                    tax_year=2026,
                    document_type=self.template1.type,
                )
            )
            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 200, response.value)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            mock_get_taxcard.assert_called()
            mock_get_person.assert_called()
            mock_render.assert_called_with(
                {
                    "0000000002": {
                        **taxreport.to_dict(),
                        **person.to_dict(),
                        "generated_date": date.today(),
                    }
                },
                self.documentbatch1.template_version,
            )
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after - document_count_before, 1)
            document = Document.objects.order_by("-pk").first()
            self.assertEqual(
                response.value.message,
                "\n".join(
                    [
                        f"New document (pk={document.pk}) for 0000000002",
                        f"Document sent at {now}.",
                    ]
                ),
            )
            self.assertEqual(document.recipient_id, "0000000002")
            self.assertEqual(document.status, DocumentStatus.SENT)

    def test_create_new_dafo_fail(self):
        now = timezone.now()
        taxreport = self.get_taxreport("0000000002", 2026)
        with (
            patch.object(
                EskatClient, "get_taxcard", return_value=taxreport
            ) as mock_get_taxcard,
            patch.object(
                DafoClient,
                "get_person",
                side_effect=NotFoundException("Dafo", "0000000002"),
            ) as mock_get_person,
            patch.object(Document, "send", autospec=True) as mock_send,
            patch.object(Template, "render") as mock_render,
            freeze_time(now),
        ):
            document_count_before = Document.objects.count()
            mock_send.side_effect = self.mock_send

            temp_dir = TemporaryDirectory()
            temp_path = Path(temp_dir.name)
            temp_fullpath = temp_path / "test.pdf"
            temp_fullpath.write_bytes(b"Rendered output")
            mock_render.return_value = (temp_path, {"0000000002": temp_fullpath})

            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000002",
                    tax_year=2026,
                    document_type=self.template1.type,
                )
            )
            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 200, response.value)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            mock_get_taxcard.assert_called()
            mock_get_person.assert_called()
            mock_render.assert_called_with(
                {
                    "0000000002": {
                        **taxreport.to_dict(),
                        "generated_date": date.today(),
                    }
                },
                self.documentbatch1.template_version,
            )
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after - document_count_before, 1)
            document = Document.objects.order_by("-pk").first()
            self.assertEqual(
                response.value.message,
                "\n".join(
                    [
                        f"New document (pk={document.pk}) for 0000000002",
                        f"Document sent at {now}.",
                    ]
                ),
            )
            self.assertEqual(document.recipient_id, "0000000002")
            self.assertEqual(document.status, DocumentStatus.SENT)

    def test_create_new_eskat_ambiguous(self):
        with (
            patch.object(
                EskatClient,
                "get_taxcard",
                side_effect=EskatMultipleObjectsReturned(
                    "Multiple TaxCards returned from eSkat for this "
                    "recipient and taxyear, needs one unambiguous."
                ),
            ) as mock_get_taxcard,
            patch.object(
                Document,
                "send",
            ) as mock_send,
            patch.object(Template, "render") as mock_render,
        ):
            document_count_before = Document.objects.count()

            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000002",
                    tax_year=2026,
                    document_type=self.template2.type,
                )
            )
            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 500)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            self.assertEqual(
                response.value.message,
                "Multiple TaxCards returned from eSkat for this "
                "recipient and taxyear, needs one unambiguous.",
            )
            mock_get_taxcard.assert_called()
            mock_render.assert_not_called()
            mock_send.assert_not_called()
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after, document_count_before)

    def test_create_existing_send_failed(self):
        taxreport = self.get_taxreport("0000000001", 2026)
        with (
            patch.object(
                EskatClient, "get_taxcard", return_value=[taxreport]
            ) as mock_get_taxcard,
            patch.object(Document, "send", autospec=True) as mock_send,
            patch.object(Template, "render") as mock_render,
        ):
            document_count_before = Document.objects.count()
            self.document1.save_status(DocumentStatus.FAILED)
            mock_send.side_effect = EboksSendingFailed("Fail because of test")

            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000001",
                    tax_year=2026,
                    document_type=self.template1.type,
                )
            )
            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 500)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            self.assertEqual(
                response.value.message,
                "\n".join(
                    [
                        f"Found existing document (pk={self.document1.pk}) "
                        f"for recipient 0000000001",
                        "It failed sending previously. Attempting to send again.",
                        "Attempted to send now, but failed with message: "
                        "Fail because of test",
                    ]
                ),
            )
            mock_get_taxcard.assert_not_called()
            mock_render.assert_not_called()
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after, document_count_before)

    def test_create_existing_already_sending(self):
        taxreport = self.get_taxreport("0000000001", 2026)
        with (
            patch.object(
                EskatClient, "get_taxcard", return_value=[taxreport]
            ) as mock_get_taxcard,
            patch.object(
                Document,
                "send",
            ) as mock_send,
            patch.object(Template, "render") as mock_render,
        ):
            document_count_before = Document.objects.count()
            self.document1.save_status(DocumentStatus.SENDING)

            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000001",
                    tax_year=2026,
                    document_type=self.template1.type,
                )
            )
            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 409)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            self.assertEqual(
                response.value.message,
                "\n".join(
                    [
                        f"Found existing document (pk={self.document1.pk}) "
                        f"for recipient 0000000001",
                        "It is currently in queue to being sent.",
                    ]
                ),
            )
            mock_get_taxcard.assert_not_called()
            mock_render.assert_not_called()
            mock_send.assert_not_called()
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after, document_count_before)

    def test_create_existing_already_sent(self):
        time1 = datetime.now(tz=get_current_timezone()) - timedelta(seconds=3600)
        time2 = timezone.now()
        taxreport = self.get_taxreport("0000000001", 2026)
        with (
            patch.object(
                EskatClient, "get_taxcard", return_value=[taxreport]
            ) as mock_get_taxcard,
            patch.object(Document, "send", autospec=True) as mock_send,
            patch.object(Template, "render") as mock_render,
            freeze_time(time2),
        ):
            document_count_before = Document.objects.count()
            self.document1.status = DocumentStatus.SENT
            self.document1.sent_time = time1
            self.document1.save(update_fields=("status", "sent_time"))
            mock_send.side_effect = self.mock_send

            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000001",
                    tax_year=2026,
                    document_type=self.template1.type,
                )
            )
            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            self.assertEqual(
                response.value.message,
                "\n".join(
                    [
                        f"Found existing document (pk={self.document1.pk}) "
                        f"for recipient 0000000001",
                        f"It has already been sent at {time1}. "
                        f"Attempting to send again.",
                        f"Document sent at {time2}.",
                    ]
                ),
            )
            mock_get_taxcard.assert_not_called()
            mock_render.assert_not_called()
            mock_send.assert_called()
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after, document_count_before)

    def test_create_new_eskat_no_data(self):
        with (
            patch.object(
                EskatClient, "get_taxcard", return_value=None
            ) as mock_get_taxcard,
            patch.object(
                Document,
                "send",
            ) as mock_send,
            patch.object(Template, "render") as mock_render,
        ):
            document_count_before = Document.objects.count()

            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000002",
                    tax_year=2026,
                    document_type=self.template2.type,
                )
            )
            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 500)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            self.assertEqual(
                response.value.message,
                "Did not get eskat data for recipient id 0000000002",
            )
            mock_get_taxcard.assert_called()
            mock_render.assert_not_called()
            mock_send.assert_not_called()
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after, document_count_before)

    def test_invalid_template(self):
        Template.objects.filter(type="TR").delete()
        with self.assertRaises(Http404) as ctx:
            DocumentAPI().get_template(
                DocumentQuerySchema(
                    recipient_id="0000000001", tax_year=2026, document_type="TR"
                )
            )
        self.assertEqual(str(ctx.exception), "Template with type TR not found")

    def test_unprepared_template(self):
        status = DocumentAPI().create_single(
            DocumentQuerySchema(
                recipient_id="0000000001",
                tax_year=2026,
                document_type="TR",
            )
        )
        self.assertEqual(status.status_code, 500)
        self.assertEqual(
            status.value.message,
            "Eskat data fetch is not implemented for document type TR",
        )

    def test_create_new_advance_registration(self):
        now = timezone.now()
        advance_tax_registration = self.get_advance_tax_registration("0000000002", 2026)
        person = self.get_person("0000000002")
        with (
            patch.object(
                EskatClient,
                "get_advance_tax_registration",
                return_value=advance_tax_registration,
            ) as mock_get_advance_tax_registration,
            patch.object(
                DafoClient, "get_person", return_value=person
            ) as mock_get_person,
            patch.object(Document, "send", autospec=True) as mock_send,
            patch.object(Template, "render") as mock_render,
            freeze_time(now),
        ):
            document_count_before = Document.objects.count()
            mock_send.side_effect = self.mock_send

            temp_dir = TemporaryDirectory()
            temp_path = Path(temp_dir.name)
            temp_fullpath = temp_path / "test.pdf"
            temp_fullpath.write_bytes(b"Rendered output")
            mock_render.return_value = (temp_path, {"0000000002": temp_fullpath})

            api = DocumentAPI()
            response = api.create_single(
                DocumentQuerySchema(
                    recipient_id="0000000002",
                    tax_year=2026,
                    document_type=self.template4.type,
                )
            )
            self.assertIsInstance(response, Status)
            self.assertEqual(response.status_code, 200, response.value)
            self.assertIsInstance(response.value, DocumentStatusSchema)
            mock_get_advance_tax_registration.assert_called()
            mock_get_person.assert_called()
            mock_render.assert_called_with(
                {
                    "0000000002": {
                        **advance_tax_registration.to_dict(),
                        **person.to_dict(),
                        "generated_date": date.today(),
                    }
                },
                self.documentbatch4.template_version,
            )
            document_count_after = Document.objects.count()
            self.assertEqual(document_count_after - document_count_before, 1)
            document = Document.objects.order_by("-pk").first()
            self.assertEqual(
                response.value.message,
                "\n".join(
                    [
                        f"New document (pk={document.pk}) for 0000000002",
                        f"Document sent at {now}.",
                    ]
                ),
            )
            self.assertEqual(document.recipient_id, "0000000002")
            self.assertEqual(document.status, DocumentStatus.SENT)
