# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
import json
import pickle
import re
import time
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import django_rq
import requests
from django.conf import settings
from django.core.files import File
from django.core.files.temp import NamedTemporaryFile
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from django_rq import get_connection
from requests import Response
from requests.exceptions import ConnectionError
from rq import SimpleWorker

import forsendelsesportal
from forsendelsesportal.clients.eboks import (
    EboksClient,
    MessageCollisionException,
    MessageFailureException,
)
from forsendelsesportal.exceptions import EboksSendingFailed, InputDataMissingException
from forsendelsesportal.models import (
    Document,
    DocumentStatus,
    EboksMessage,
    EboksSendJob,
    FillBatchJob,
    JobResult,
)
from forsendelsesportal.tests.base import (
    DocumentTestMixin,
    TestCase,
)


class EboksTestMixin:

    client_cert_file = NamedTemporaryFile(suffix=".crt")
    client_key_file = NamedTemporaryFile(suffix=".key")

    @property
    def data(self) -> bytes:
        test_pdf: Path = self.resources_dir / "eboks" / "test.pdf"
        return test_pdf.read_bytes()

    @classmethod
    def mock_response(cls, status_code: int = 200, content: bytes = b""):
        response = Response()
        response.status_code = status_code
        response._content = content
        return response

    @classmethod
    def test_settings(cls, **kwargs):
        return {
            **settings.EBOKS,
            "email_instead": False,
            "client_certificate": {
                "cert": cls.client_cert_file.name,
                "key": cls.client_key_file.name,
            },
            **kwargs,
        }

    @staticmethod
    def get_xml(document: Document):
        return EboksClient.generate_xml(
            document.recipient_id,
            document.eboks_title,
            settings.EBOKS["content_type"],
            document.pdf_data,
        )


@override_settings(EBOKS=EboksTestMixin.test_settings())
class SendTest(EboksTestMixin, DocumentTestMixin, TestCase):

    @staticmethod
    def mock_request(recipient_status, post_processing_status, fails=0, status=200):
        mock = MagicMock()

        def side_effect(method, url, params, data, **kwargs):
            if mock.fails > 0:
                mock.fails -= 1
                raise ConnectionError
            m = re.search(
                r"/int/rest/srv.svc/3/dispatchsystem/1234/dispatches/([^/]+)", url
            )
            if m is None:
                raise Exception("No match")
            message_id = m.group(1)

            response = Response()
            response.status_code = status
            if status == 200:
                response._content = json.dumps(
                    {
                        "message_id": message_id,
                        "recipients": [
                            {
                                "status": recipient_status,
                                "post_processing_status": post_processing_status,
                            }
                        ],
                    }
                ).encode("utf-8")
            return response

        mock.fails = fails
        mock.side_effect = side_effect
        return mock

    @override_settings(EBOKS=EboksTestMixin.test_settings())
    @patch.object(requests.sessions.Session, "request")
    def test_send_success(self, mock_request: Mock):
        mock_request.side_effect = self.mock_request("", "")
        self.document1.send()

        message: EboksMessage = self.document1.eboksmessage_set.first()
        self.assertIsNotNone(message)
        message_id = message.message_id

        xml = self.get_xml(self.document1)

        mock_request.assert_called_with(
            "PUT",
            f"https://eboxtest.nanoq.gl/int/rest/srv.svc/3/"
            f"dispatchsystem/1234/dispatches/{message_id}",
            None,
            xml,
            timeout=60,
        )

        self.assertEqual(message.status, DocumentStatus.SENT)
        self.assertIsNotNone(message.pk)
        self.assertEqual(message.message_id, message_id)

    @patch.object(requests.sessions.Session, "request")
    def test_send_postprocessing(self, mock_request):
        mock_request.side_effect = self.mock_request("exempt", "pending")
        self.document1.send()

        message: EboksMessage = self.document1.eboksmessage_set.first()
        self.assertIsNotNone(message)
        message_id = message.message_id

        xml = self.get_xml(self.document1)

        mock_request.assert_called_with(
            "PUT",
            f"https://eboxtest.nanoq.gl/int/rest/srv.svc/3/"
            f"dispatchsystem/1234/dispatches/{message_id}",
            None,
            xml,
            timeout=60,
        )
        self.assertEqual(message.status, DocumentStatus.PRINT_QUEUED)
        self.assertIsNotNone(message.pk)
        self.assertEqual(message.message_id, message_id)

    @patch.object(requests.sessions.Session, "request")
    @patch.object(time, "sleep")
    def test_send_collision(self, mock_sleep, mock_request):
        mock_sleep.return_value = None
        mock_request.side_effect = self.mock_request("exempt", "pending", 0, 419)

        with self.assertRaises(EboksSendingFailed) as ctx:
            self.document1.send()
        self.assertIsInstance(ctx.exception.__cause__, MessageCollisionException)
        mock_sleep.assert_not_called()
        self.assertEqual(self.document1.status, DocumentStatus.FAILED)

    @patch.object(requests.sessions.Session, "request")
    @patch.object(time, "sleep")
    def test_send_error(self, mock_sleep, mock_request):
        mock_sleep.return_value = None
        mock_request.side_effect = self.mock_request("exempt", "pending", 0, 400)

        with self.assertRaises(EboksSendingFailed) as ctx:
            self.document1.send()
        self.assertIsInstance(ctx.exception.__cause__, MessageFailureException)
        mock_sleep.assert_not_called()
        self.assertEqual(self.document1.status, DocumentStatus.FAILED)

        mock_request.side_effect = self.mock_request("exempt", "pending", 0, 403)

        with self.assertRaises(EboksSendingFailed) as ctx:
            self.document1.send()
        self.assertIsInstance(ctx.exception.__cause__, MessageFailureException)
        mock_sleep.assert_not_called()
        self.assertEqual(self.document1.status, DocumentStatus.FAILED)

    @patch.object(requests.sessions.Session, "request")
    def test_send_retry(self, mock_request):
        xml = self.get_xml(self.document1)
        for blockings in range(1, 5):
            # Must patch inside loop to get correct number of sleep() calls
            with patch.object(time, "sleep") as mock_sleep:
                mock_sleep.return_value = None
                mock_request.side_effect = self.mock_request(
                    "exempt", "pending", blockings
                )
                self.document1.send()
                message = self.document1.eboksmessage_set.order_by("-pk").first()
                mock_request.assert_called_with(
                    "PUT",
                    f"https://eboxtest.nanoq.gl/int/rest/srv.svc/3/"
                    f"dispatchsystem/1234/dispatches/{message.message_id}",
                    None,
                    xml,
                    timeout=60,
                )
                mock_sleep.assert_called_with(10)
                self.assertEqual(len(mock_sleep.mock_calls), blockings)
                self.assertEqual(message.status, DocumentStatus.PRINT_QUEUED)
                self.assertIsNotNone(message.pk)

    @patch.object(requests.sessions.Session, "request")
    def test_send_retry_errorcode(self, mock_request):
        with patch.object(time, "sleep") as mock_sleep:
            xml = self.get_xml(self.document1)
            mock_sleep.return_value = None
            mock_request.side_effect = self.mock_request("exempt", "pending", 0, 500)

            with self.assertRaises(EboksSendingFailed) as ctx:
                self.document1.send()
            self.assertIsInstance(ctx.exception.__cause__, MessageFailureException)
            message = self.document1.eboksmessage_set.order_by("-pk").first()
            mock_request.assert_called_with(
                "PUT",
                f"https://eboxtest.nanoq.gl/int/rest/srv.svc/3/"
                f"dispatchsystem/1234/dispatches/{message.message_id}",
                None,
                xml,
                timeout=60,
            )
            mock_sleep.assert_called_with(10)
            self.assertEqual(len(mock_sleep.mock_calls), 5)
            self.assertEqual(message.status, DocumentStatus.FAILED)
            self.assertIsNotNone(message.pk)

    @patch.object(requests.sessions.Session, "request")
    def test_send_retry_fail(self, mock_request):
        with patch.object(time, "sleep") as mock_sleep:
            xml = self.get_xml(self.document1)
            mock_sleep.return_value = None
            mock_request.side_effect = self.mock_request("exempt", "pending", 6)
            with self.assertRaises(
                Exception,
                msg="Failed to send message to ebox; "
                "retried 5 times spaced 10 seconds apart. Last exception was:",
            ):
                with self.assertRaises(MessageFailureException):
                    self.document1.send()
                message = self.document1.eboksmessage_set.order_by("-pk").first()

                mock_request.assert_called_with(
                    "PUT",
                    f"https://eboxtest.nanoq.gl/int/rest/srv.svc/3/"
                    f"dispatchsystem/1234/dispatches/{message.message_id}",
                    None,
                    xml,
                    timeout=60,
                )
                mock_sleep.assert_called_with(10)
                self.assertEqual(len(mock_sleep.mock_calls), 5)
                self.assertEqual(message.status, "post_processing")
                self.assertEqual(message.recipient_status, "exempt")
                self.assertIsNotNone(message.pk)


class EboksXmlTest(EboksTestMixin, TestCase):
    def test_generate_xml_company(self):
        xml = EboksClient.generate_xml(
            "12345678", "EboksTest", 179343, self.data
        ).decode("utf-8")
        self.assertIsNotNone(re.search(r"<Id>12345678</Id>", xml))
        self.assertIsNotNone(re.search(r"<Type>V</Type>", xml))
        self.assertIsNotNone(re.search(r"<Nationality>DK</Nationality>", xml))
        self.assertIsNotNone(re.search(r"<ContentTypeId>179343</ContentTypeId>", xml))
        self.assertIsNotNone(re.search(r"<Title>EboksTest</Title>", xml))
        self.assertIsNotNone(re.search(r"<FileExtension>pdf</FileExtension>", xml))

    def test_generate_xml_person(self):
        xml = EboksClient.generate_xml(
            "1234567890", "EboksTest", 179343, self.data
        ).decode("utf-8")
        self.assertIsNotNone(re.search(r"<Id>1234567890</Id>", xml))
        self.assertIsNotNone(re.search(r"<Type>P</Type>", xml))
        self.assertIsNotNone(re.search(r"<Nationality>DK</Nationality>", xml))
        self.assertIsNotNone(re.search(r"<ContentTypeId>179343</ContentTypeId>", xml))
        self.assertIsNotNone(re.search(r"<Title>EboksTest</Title>", xml))
        self.assertIsNotNone(re.search(r"<FileExtension>pdf</FileExtension>", xml))

    def test_generate_xml_invalid(self):
        with self.assertRaises(ValueError, msg="cpr/cvr must be all digits"):
            EboksClient.generate_xml("1234567A", "EboksTest", 179343, self.data)
        with self.assertRaises(
            ValueError, msg="unknown recipient type for: {123456789}"
        ):
            EboksClient.generate_xml("123456789", "EboksTest", 179343, self.data)


@override_settings(EBOKS=EboksTestMixin.test_settings())
class FinalStatusTest(EboksTestMixin, DocumentTestMixin, TestCase):

    @classmethod
    def mock_request(cls, message_id, post_status):
        mock = MagicMock()

        def side_effect(method, url, params, data, **kwargs):
            client_id = settings.EBOKS["client_id"]
            if (
                method == "GET"
                and url == f"https://eboxtest.nanoq.gl/rest/messages/{client_id}/"
                and "abcdefgh" in params["message_id"]
            ):

                return cls.mock_response(
                    200,
                    json.dumps(
                        [
                            {
                                "message_id": message_id,
                                "proxy_response_code": 200,
                                "proxy_error": None,
                                "modified_at": timezone.now().isoformat(),
                                "recipients": [
                                    {
                                        "nr": "12345678",
                                        "recipient_type": "V",
                                        "nationality": "DK",
                                        "status": "exempt",
                                        "reject_reason": None,
                                        "post_processing_status": post_status,
                                    }
                                ],
                            }
                        ]
                    ).encode("utf-8"),
                )
            return cls.mock_response(404)

        mock.side_effect = side_effect
        return mock

    @patch.object(requests.sessions.Session, "request")
    def test_update_final_statuses(self, mock_request):
        message = EboksMessage.objects.create(
            document=self.document1,
            message_id="abcdefgh",
            status=DocumentStatus.PRINT_QUEUED,
            post_processing_status="pending",
        )

        mock_request.side_effect = self.mock_request(
            message.message_id, "remote printed"
        )
        call_command("eboks_update_status")
        message.refresh_from_db()
        self.assertEqual(message.status, DocumentStatus.PRINTED)
        self.assertEqual(message.post_processing_status, "remote printed")

    @patch.object(requests.sessions.Session, "request")
    def test_update_final_statuses_still_processing(self, mock_request):
        message = EboksMessage.objects.create(
            document=self.document1,
            message_id="abcdefgh",
            status=DocumentStatus.PRINT_QUEUED,
            post_processing_status="pending",
        )

        mock_request.side_effect = self.mock_request(message.message_id, "pending")
        with EboksClient.from_settings() as client:
            EboksMessage.update_final_statuses(client)
        message.refresh_from_db()
        self.assertEqual(message.status, DocumentStatus.PRINT_QUEUED)
        self.assertEqual(message.post_processing_status, "pending")

    @patch.object(requests.sessions.Session, "request")
    def test_update_final_statuses_still_processing_2(self, mock_request):
        message = EboksMessage.objects.create(
            document=self.document1,
            message_id="abcdefgh",
            status=DocumentStatus.PRINT_QUEUED,
            post_processing_status="pending",
        )

        mock_request.side_effect = self.mock_request(
            message.message_id, "address resolved"
        )
        EboksMessage.update_final_statuses()
        message.refresh_from_db()
        self.assertEqual(message.status, DocumentStatus.PRINT_QUEUED)
        self.assertEqual(message.post_processing_status, "address resolved")

    @patch.object(requests.sessions.Session, "request")
    def test_update_final_statuses_not_found(self, mock_request):
        message = EboksMessage.objects.create(
            document=self.document1,
            message_id="abcdefgh",
            status=DocumentStatus.PRINT_QUEUED,
            post_processing_status="pending",
        )

        mock_request.side_effect = self.mock_request(
            message.message_id, "address not found"
        )
        with EboksClient.from_settings() as client:
            EboksMessage.update_final_statuses(client)
        message.refresh_from_db()
        self.assertEqual(message.status, DocumentStatus.FAILED)
        self.assertEqual(message.post_processing_status, "address not found")

    @patch.object(requests.sessions.Session, "request")
    def test_update_final_statuses_none(self, mock_request):
        # Not initializing anything
        call_command("eboks_update_status")
        mock_request.assert_not_called()

    @patch.object(requests.sessions.Session, "request")
    def test_update_final_statuses_already_processed(self, mock_request):
        message = EboksMessage.objects.create(
            document=self.document1,
            message_id="abcdefgh",
            status=DocumentStatus.PRINTED,
            post_processing_status="remote printed",
        )

        with EboksClient.from_settings() as client:
            EboksMessage.update_final_statuses(client)
        mock_request.assert_not_called()
        message.refresh_from_db()
        self.assertEqual(message.status, DocumentStatus.PRINTED)
        self.assertEqual(message.post_processing_status, "remote printed")


@override_settings(EBOKS=EboksTestMixin.test_settings())
class ClientInfoTest(EboksTestMixin, DocumentTestMixin, TestCase):

    @staticmethod
    def mock_request(fails=0):
        mock = MagicMock()

        def side_effect(method, url, params, data, **kwargs):
            if mock.fails > 0:
                mock.fails -= 1
                raise ConnectionError
            m = re.search(r"/rest/client/([^/]+)/", url)
            if m is None:
                raise Exception("No match")
            client_id = m.group(1)

            response = Response()
            response.status_code = 200
            response._content = json.dumps(
                {
                    "id": client_id,
                    "enable": True,
                    "name": "TestSystem",
                    "organisational_path": "test/testsystem",
                }
            ).encode("utf-8")
            return response

        mock.fails = fails
        mock.side_effect = side_effect
        return mock

    @patch.object(requests.sessions.Session, "request")
    def test_get_client_info_success(self, mock_request):
        mock_request.side_effect = self.mock_request()
        client = EboksClient.from_settings()
        client_info = client.get_client_info()
        self.assertIsInstance(client_info, dict)
        self.assertEqual(client_info["name"], "TestSystem")
        self.assertEqual(client_info["organisational_path"], "test/testsystem")
        self.assertEqual(client_info["enable"], True)
        self.assertEqual(client_info["id"], "aa")


@override_settings(EBOKS=EboksTestMixin.test_settings())
class ClientTest(EboksTestMixin, TestCase):

    def test_missing_files(self):
        with self.settings(
            EBOKS=self.test_settings(
                client_certificate={
                    "cert": "/non-existent-file",
                    "key": EboksTestMixin.test_settings()["client_certificate"]["key"],
                }
            )
        ):
            with self.assertRaises(FileNotFoundError):
                EboksClient.from_settings()
        with self.settings(
            EBOKS=self.test_settings(
                client_certificate={
                    "cert": EboksTestMixin.test_settings()["client_certificate"][
                        "cert"
                    ],
                    "key": "/non-existent-file",
                }
            )
        ):
            with self.assertRaises(FileNotFoundError):
                EboksClient.from_settings()

    def test_verify(self):
        with self.settings(
            EBOKS={
                **settings.EBOKS,
                "verify": "/server.crt",
            }
        ):
            client = EboksClient.from_settings()
            self.assertEqual(client.verify, "/server.crt")
            self.assertEqual(client.session.verify, "/server.crt")


@override_settings(EBOKS=EboksTestMixin.test_settings())
class EboksSendMgmtCmdTest(EboksTestMixin, DocumentTestMixin, TestCase):

    def test_management_command(self):
        with patch.object(Document, "send") as mock_send:
            self.document1.save_status(DocumentStatus.QUEUED)
            call_command("eboks_send")
            mock_send.assert_called()

    def test_management_command_error(self):
        with patch.object(Document, "send", side_effect=Exception("Test error")):
            self.document1.save_status(DocumentStatus.QUEUED)
            out = StringIO()
            call_command("eboks_send", stdout=out)
            self.assertEqual(out.getvalue(), "Failed sending to eBoks: Test error\n")


class EboksJobTest(EboksTestMixin, DocumentTestMixin, TestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.create_job = FillBatchJob.objects.create(
            batch=cls.documentbatch1,
            tax_year=2026,
            recipient_id_list="0000000001,0000000002",
        )
        cls.job: EboksSendJob = EboksSendJob.objects.create(
            batch=cls.documentbatch1,
            recipient_id_list="0000000001,0000000002",
            creation_job=cls.create_job,
        )

    def setUp(self):
        connection = get_connection("eboks")
        pdf_key = f"shared:pdf:{self.create_job.pk}"
        connection.set(
            pdf_key,
            pickle.dumps({"pdf_job_1": ["0000000001", "0000000002"]}),
            ex=10 * 60 * 60,
        )

    def test_recipient_ids(self):
        with self.assertRaises(ValueError) as ctx:
            self.job.recipient_ids = ["0000000001,0000000002"]
        self.assertEqual(str(ctx.exception), "recipient_id may not contain comma")
        self.job.recipient_ids = ["0000000001", "0000000002"]

    def test_log_exception(self):
        connection = get_connection("eboks")
        pdf_key = f"shared:pdf:{self.create_job.pk}"
        connection.set(
            pdf_key,
            pickle.dumps({"pdf_job_1": ["0000000001", "0000000002"]}),
            ex=10 * 60 * 60,
        )
        with (
            patch.object(EboksSendJob.logger, "exception") as mock_log,
            patch.object(
                forsendelsesportal.models,
                "get_current_job",
                side_effect=Exception("Test"),
            ),
            patch.object(EboksClient, "from_settings"),
            override_settings(RQ_QUEUES={"eboks_test": settings.REDIS}),
        ):
            connection = get_connection("eboks_test")
            self.job.run("eboks_test")
            worker = SimpleWorker(
                [django_rq.get_queue("eboks_test")], connection=connection
            )
            worker.work(burst=True)
            mock_log.assert_called()

    def test_send_fail_dependency(self):
        connection = get_connection("eboks")
        pdf_key = f"shared:pdf:{self.create_job.pk}"
        connection.set(
            pdf_key,
            pickle.dumps({"pdf_job_1": ["0000000001", "0000000002"]}),
            ex=10 * 60 * 60,
        )
        current_job = MagicMock()
        dependency = MagicMock()
        current_job.fetch_dependencies.return_value = [dependency]
        dependency.return_value.return_value = JobResult(
            job_result_data=None, exception=Exception("Test")
        )
        dependency.meta["job_type"] = FillBatchJob.TYPE_PDF
        with (
            patch.object(
                forsendelsesportal.models, "get_current_job", return_value=current_job
            ),
            patch.object(EboksClient, "from_settings"),
        ):
            result = EboksSendJob.send_eboks(self.documentbatch1.pk, "0000000001")
            self.assertIsInstance(result.exception, InputDataMissingException)
            self.assertEqual(result.failed_ids, ["0000000001"])

    def test_send_fail_missing_document(self):
        with (
            patch.object(forsendelsesportal.models, "get_current_job"),
            patch.object(Document, "send") as mock_send,
            patch.object(EboksClient, "from_settings"),
        ):
            self.document1.delete()
            result = EboksSendJob.send_eboks(self.documentbatch1.pk, "0000000001")
            self.assertEqual(result.failed_ids, ["0000000001"])
            mock_send.assert_not_called()

    def test_send_success(self):
        with (
            patch.object(forsendelsesportal.models, "get_current_job"),
            patch.object(Document, "send") as mock_send,
            patch.object(EboksClient, "from_settings"),
        ):
            result = EboksSendJob.send_eboks(self.documentbatch1.pk, "0000000001")
            self.assertEqual(result.completed_ids, ["0000000001"])
            mock_send.assert_called()

    def test_full_run(self):
        connection = get_connection("eboks")
        pdf_key = f"shared:pdf:{self.create_job.pk}"
        connection.set(
            pdf_key,
            pickle.dumps({"pdf_job_1": ["0000000001", "0000000002"]}),
            ex=10 * 60 * 60,
        )
        current_job = MagicMock()
        dependency = MagicMock()
        current_job.fetch_dependencies.return_value = [dependency]
        dependency.return_value.return_value = JobResult(
            job_result_data={}, completed_ids=["0000000001"]
        )
        dependency.meta["job_type"] = FillBatchJob.TYPE_PDF
        Document.objects.create(
            status=DocumentStatus.GENERATED,
            document=File(BytesIO(b"testdata"), name="test.pdf"),
            batch=self.documentbatch1,
            tax_year=2026,
            recipient_id="0000000002",
        )

        with (
            patch.object(
                forsendelsesportal.models, "get_current_job", return_value=current_job
            ),
            patch.object(Document, "send"),
            patch("forsendelsesportal.clients.eboks.EboksClient.from_settings"),
            patch("forsendelsesportal.models.EboksClient.from_settings"),
            patch.object(EboksClient, "from_settings"),
            override_settings(RQ_QUEUES={"eboks_test": settings.REDIS}),
        ):
            connection = get_connection("eboks_test")
            self.job.run("eboks_test")
            worker = SimpleWorker(
                [django_rq.get_queue("eboks_test")], connection=connection
            )
            worker.work(burst=True)
            self.job.refresh_from_db()
            self.assertTrue(self.job.complete)

    def test_full_run_createjob_completed(self):
        Document.objects.create(
            status=DocumentStatus.GENERATED,
            document=File(BytesIO(b"testdata"), name="test.pdf"),
            batch=self.documentbatch1,
            tax_year=2026,
            recipient_id="0000000002",
        )

        self.create_job.complete = True
        self.create_job.save()

        with (
            patch.object(forsendelsesportal.models, "get_current_job"),
            patch.object(Document, "send"),
            patch("forsendelsesportal.clients.eboks.EboksClient.from_settings"),
            patch("forsendelsesportal.models.EboksClient.from_settings"),
            patch.object(EboksClient, "from_settings"),
            override_settings(RQ_QUEUES={"eboks_test": settings.REDIS}),
        ):
            connection = get_connection("eboks_test")
            self.job.run("eboks_test")
            worker = SimpleWorker(
                [django_rq.get_queue("eboks_test")], connection=connection
            )
            worker.work(burst=True)
            self.job.refresh_from_db()
            self.assertTrue(self.job.complete)
