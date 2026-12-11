import json
import pickle
import shutil
from datetime import date, datetime
from pathlib import Path, PosixPath
from tempfile import TemporaryDirectory
from typing import Dict
from unittest.mock import MagicMock, patch
from urllib.parse import urlencode
from uuid import uuid4

import django_rq
from bs4 import BeautifulSoup
from django.conf import settings
from django.core.management import call_command
from django.http import JsonResponse
from django.test import override_settings
from django.urls import reverse
from django_rq.connection_utils import get_connection
from login.models import User
from redis import Redis
from rq import SimpleWorker
from unittest_parametrize import ParametrizedTestCase, parametrize

from forsendelsesportal.clients import DafoClient, EskatClient
from forsendelsesportal.exceptions import (
    AlreadyApprovedException,
    AlreadySubmittedException,
    CannotApproveException,
    CannotRevokeException,
    CannotSubmitException,
    NotFoundException,
)
from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentType,
    EboksSendJob,
    FillBatchJob,
    JobResult,
    Template,
)
from forsendelsesportal.odt import ODTUtil
from forsendelsesportal.tests.base import (
    DafoTestMixin,
    DocumentBatchTestMixin,
    DocumentTestMixin,
    TemplateTestMixin,
    TestCase,
    ViewTestMixin,
)
from forsendelsesportal.views import (
    DocumentBatchApprovalView,
    DocumentBatchCreateView,
    DocumentBatchDetailView,
    DocumentBatchEboksSendView,
    DocumentBatchEboksTitleView,
    DocumentBatchIdMapView,
    DocumentBatchListView,
    DocumentBatchSubmitForApprovalView,
)


class DocumentBatchModelTest(DocumentBatchTestMixin, TestCase):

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
                temp_path,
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
                {"0000000001": {"foo": "bar"}, "0000000002": {"foo": "bat"}},
                self.documentbatch1.template_version,
            )
            mock_set_document.assert_called_with(temp_fullpath)

            temp_dir = TemporaryDirectory()
            temp_path = Path(temp_dir.name)
            temp_fullpath = temp_path / "test.pdf"
            temp_fullpath.write_bytes(b"Rendered output")
            mock_render.return_value = (
                temp_path,
                {"0000000001": temp_fullpath, "0000000002": temp_fullpath},
            )

            document_count_before = Document.objects.count()

            self.documentbatch1.create_documents(
                contexts={"0000000001": {"foo": "bar"}, "0000000002": {"foo": "bat"}},
                tax_year=2026,
                version=1,
            )
            document_count_after = Document.objects.count()
            self.assertEqual(self.documentbatch1.document_set.count(), 4)
            self.assertEqual(document_count_after - document_count_before, 2)
            mock_render.assert_called_with(
                {"0000000001": {"foo": "bar"}, "0000000002": {"foo": "bat"}}, 1
            )
            mock_set_document.assert_called_with(temp_fullpath)

    def test_str(self):
        self.assertEqual(
            str(self.documentbatch1),
            f"DocumentBatch {self.documentbatch1.pk} "
            f"({DocumentType.TAX_CARD.label})",
        )


class DocumentBatchListTest(ViewTestMixin, DocumentTestMixin, TestCase):
    view_class = DocumentBatchListView

    def view_get(self, user):
        return self.request_get(user, reverse("forsendelsesportal:batch_list"))

    def test_queryset(self):
        view: DocumentBatchListView
        view, response = self.view_get(self.admin_user)
        data = view.get_table_data()
        self.assertEqual(data.count(), 2)
        batch = data.first()
        self.assertEqual(batch.pk, self.documentbatch1.pk)
        self.assertIsInstance(batch, DocumentBatch)
        self.assertTrue(hasattr(batch, "document_count"))
        self.assertEqual(batch.document_count, 1)

    def test_filter(self):
        batch_template_types = (
            self.documentbatch1.template.type,
            self.documentbatch4.template.type,
        )
        expect_no_results = {
            "tax_year": (self.document1.tax_year - 1, self.document1.tax_year + 1),
            "template_type": filter(
                lambda t: t not in batch_template_types, DocumentType
            ),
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

    def test_access_reader(self):
        view, response = self.view_get(self.reader_user)
        self.assertEqual(response.status_code, 200)

    def test_access_caseworker(self):
        view, response = self.view_get(self.caseworker_user)
        self.assertEqual(response.status_code, 403)

    def test_access_editor(self):
        view, response = self.view_get(self.editor_user)
        self.assertEqual(response.status_code, 403)

    def test_access_administrator(self):
        view, response = self.view_get(self.administrator_user)
        self.assertEqual(response.status_code, 200)


class DocumentBatchCreateViewTest(ViewTestMixin, TemplateTestMixin, TestCase):
    view_class = DocumentBatchCreateView

    def view_get(self, user):
        return self.request_get(user, reverse("forsendelsesportal:batch_create"))

    def view_post(self, user, data):
        return self.request_post(
            user,
            reverse("forsendelsesportal:batch_create"),
            data,
        )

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

    def test_render(self):
        view, response = self.view_get(self.admin_user)
        response.render()
        soup = BeautifulSoup(response.content, "html.parser")
        template_select = soup.find("select", id="id_template")
        options = {
            int(child["value"]): child.text
            for child in template_select.find_all("option")
            if child["value"] != ""
        }
        self.assertEqual(
            options,
            {
                template.id: template.document_type.label
                for template in (
                    self.template1,
                    self.template2,
                    self.template3,
                    self.template4,
                    self.template5,
                )
            },
        )

    def test_submit(self):
        batch_count_before = DocumentBatch.objects.count()
        self.view_post(
            self.admin_user,
            {
                "template": self.template1.pk,
                "tax_year": 2026,
                "recipient_ids": "0000000001,0000000002",
            },
        )
        self.assertEqual(DocumentBatch.objects.count() - batch_count_before, 1)
        batch = DocumentBatch.objects.order_by("-pk").first()
        self.assertEqual(batch.template, self.template1)
        self.assertEqual(batch.template_version, self.template1.version_count)


class BatchCreateJobTest(DocumentBatchTestMixin, DafoTestMixin, TestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.job: FillBatchJob = FillBatchJob.objects.create(
            batch=cls.documentbatch1,
            tax_year=2026,
            recipient_id_list="0000000001,0000000002",
        )

    def tearDown(self):
        get_connection("fetch").flushall()

    def test_get_eskat_info(self):

        with override_settings(
            ESKAT_LOAD_DUMMY=True, FIXTURES_FOLDER=TestCase.resources_dir
        ):
            jobresult = self.job.get_eskat_info(
                self.documentbatch1.pk,
                self.template1.pk,
                "0000000001",
                2026,
                self.documentbatch1.template.type,
                connection_queue_name="fetch",
            )
            self.assertIsInstance(jobresult, JobResult)
            self.assertIsNone(jobresult.exception)
            self.assertEqual(jobresult.completed_ids, ["0000000001"])
            self.assertEqual(
                jobresult.job_result_data,
                EskatClient.from_settings()
                .get_taxcard(cpr="0000000001", year=2026)
                .to_dict(),
            )

            with self.assertRaises(NotFoundException) as ctx:
                jobresult = self.job.get_eskat_info(
                    self.documentbatch1.pk,
                    self.template1.pk,
                    "9999999999",
                    2026,
                    self.documentbatch1.template.type,
                    connection_queue_name="fetch",
                )
            self.assertIsNotNone(ctx.exception)
            self.assertIsInstance(ctx.exception, NotFoundException)
            self.assertEqual(
                str(ctx.exception),
                "Recipient id 9999999999 was not found at eSkat",
            )

    def test_get_dafo_info(self):

        with (
            override_settings(
                PITU={**BatchCreateJobTest.pitu_test_settings, "load_dummy": True},
                FIXTURES_FOLDER=TestCase.resources_dir,
            ),
            patch(
                "forsendelsesportal.models.get_current_job", return_value=MagicMock()
            ),
        ):

            jobresult = self.job.get_dafo_info(
                "0000000001",
                connection_queue_name="fetch",
            )
            self.assertIsInstance(jobresult, JobResult)
            self.assertIsNone(jobresult.exception)
            self.assertEqual(jobresult.completed_ids, ["0000000001"])
            self.assertEqual(
                jobresult.job_result_data,
                DafoClient.from_settings().get_person(cpr="0000000001").to_dict(),
            )

            with self.assertRaises(NotFoundException) as ctx:
                jobresult = self.job.get_dafo_info(
                    "9999999999",
                    connection_queue_name="fetch",
                )
            self.assertIsInstance(ctx.exception, NotFoundException)
            self.assertEqual(
                str(ctx.exception),
                "Recipient id 9999999999 was not found at Datafordeler",
            )

    def test_render_odt_missing_eskat_data(self):
        odt_data = ODTUtil.load_to_memory(self.template1.full_path())
        odt_key = "shared:odt:test"
        redis_conn = get_connection("odt")
        redis_conn.set(odt_key, pickle.dumps(odt_data), ex=60 * 60)
        with (
            TemporaryDirectory() as tmp_dir,
            patch("forsendelsesportal.models.get_current_job"),
            patch.object(ODTUtil, "render_single") as mock_render_single,
            patch.object(FillBatchJob, "get_eskat_info"),
            patch.object(FillBatchJob, "get_dafo_info"),
        ):
            result = self.job.render_odt(
                1,
                1,
                "0000000001",
                2026,
                odt_key,
                Path(tmp_dir),
                "TC",
                connection_queue_name="odt",
            )
            self.assertIsInstance(result, JobResult)
            self.assertEqual(result.completed_ids, [])
            self.assertEqual(result.failed_ids, ["0000000001"])
            self.assertIsNotNone(result.exception)
            self.assertEqual(
                str(result.exception),
                "Missing input data from eskat in ODT rendering",
            )
            mock_render_single.assert_not_called()

    def test_render_odt_missing_dafo_data(self):
        odt_data = ODTUtil.load_to_memory(self.template1.full_path())
        odt_key = "shared:odt:test"
        redis_conn = get_connection("odt")
        redis_conn.set(odt_key, pickle.dumps(odt_data), ex=60 * 60)
        with (
            TemporaryDirectory() as tmp_dir,
            patch("forsendelsesportal.models.get_current_job"),
            patch.object(ODTUtil, "render_single") as mock_render_single,
            patch.object(FillBatchJob, "get_dafo_info"),
        ):

            eskat_file = Path(tmp_dir) / "0000000001.eskat"
            eskat_file.write_bytes(pickle.dumps({"foo": "bar"}))

            result = self.job.render_odt(
                1,
                1,
                "0000000001",
                2026,
                odt_key,
                Path(tmp_dir),
                "TC",
                connection_queue_name="odt",
            )
            self.assertIsInstance(result, JobResult)
            self.assertEqual(result.completed_ids, ["0000000001"])
            self.assertEqual(result.failed_ids, [])

            mock_render_single.assert_called()

    def test_render_odt_success(self):
        odt_data = ODTUtil.load_to_memory(self.template1.full_path())
        odt_key = "shared:odt:test"
        redis_conn = get_connection("odt")
        redis_conn.set(odt_key, pickle.dumps(odt_data), ex=60 * 60)

        with (
            TemporaryDirectory() as tmp_dir,
            patch(
                "forsendelsesportal.models.get_current_job", return_value=MagicMock()
            ),
            patch.object(ODTUtil, "render_single") as mock_render_single,
        ):
            eskat_file = Path(tmp_dir) / "0000000001.eskat"
            eskat_file.write_bytes(pickle.dumps({"foo": "bar"}))

            dafo_file = Path(tmp_dir) / "0000000001.dafo"
            dafo_file.write_bytes(pickle.dumps({"foo": "bar"}))

            result = self.job.render_odt(
                1,
                1,
                "0000000001",
                2026,
                odt_key,
                Path(tmp_dir),
                "TC",
                connection_queue_name="odt",
            )
            self.assertIsInstance(result, JobResult)
            self.assertEqual(result.completed_ids, ["0000000001"])
            self.assertIs(type(result.job_result_data), dict)
            self.assertEqual(result.job_result_data["recipient_id"], "0000000001")
            self.assertIs(type(result.job_result_data["out_filename"]), PosixPath)
            self.assertEqual(
                result.job_result_data["out_filename"].name,
                (Path(tmp_dir) / "0000000001.odt").name,
            )
            mock_render_single.assert_called()

    def test_render_odt_success_extra_data(self):
        odt_data = ODTUtil.load_to_memory(self.template1.full_path())
        odt_key = "shared:odt:test"
        redis_conn = get_connection("odt")
        redis_conn.set(odt_key, pickle.dumps(odt_data), ex=60 * 60)

        with (
            TemporaryDirectory() as tmp_dir,
            patch(
                "forsendelsesportal.models.get_current_job", return_value=MagicMock()
            ),
            patch.object(ODTUtil, "render_single") as mock_render_single,
        ):
            eskat_file = Path(tmp_dir) / "0000000001.eskat"
            eskat_file.write_bytes(pickle.dumps({"foo": "bar"}))

            dafo_file = Path(tmp_dir) / "0000000001.dafo"
            dafo_file.write_bytes(pickle.dumps({"foo": "bar"}))

            self.job.extra_context = {"generated_date": date(2026, 1, 1)}
            self.job.save()
            self.job.refresh_from_db()

            result = self.job.render_odt(
                1,
                1,
                "0000000001",
                2026,
                odt_key,
                Path(tmp_dir),
                "TC",
                connection_queue_name="odt",
                extra_context=self.job.extra_context,
            )
            self.assertIsInstance(result, JobResult)
            self.assertEqual(result.completed_ids, ["0000000001"])
            self.assertIs(type(result.job_result_data), dict)
            self.assertEqual(result.job_result_data["recipient_id"], "0000000001")
            self.assertIs(type(result.job_result_data["out_filename"]), PosixPath)
            self.assertEqual(
                result.job_result_data["out_filename"].name,
                (Path(tmp_dir) / "0000000001.odt").name,
            )
            mock_render_single.assert_called()

    def test_render_pdf_missing_input_data(self):
        with (
            patch(
                "forsendelsesportal.models.get_current_job", return_value=MagicMock()
            ) as mock_get_current_job,
            patch.object(ODTUtil, "to_pdf") as mock_to_pdf,
        ):

            mock_get_current_job.return_value.meta = {"items": ["0000000001"]}

            work_dir = TemporaryDirectory()

            eskat_file = Path(work_dir.name) / "0000000001.eskat"
            eskat_file.write_bytes(pickle.dumps({"registration_date": datetime.now()}))

            pdf_path = Path(work_dir.name)
            pdf_file_path = pdf_path / "0000000001.pdf"
            pdf_file_path.write_bytes(b"Dummy data")

            mock_to_pdf.return_value = (pdf_path, {"0000000001": pdf_file_path})

            result = self.job.render_pdf_chunk(
                self.documentbatch1.pk,
                1,
                2026,
                pdf_path,
                connection_queue_name="pdf",
            )

            self.assertIsInstance(result, JobResult)
            self.assertEqual(result.failed_ids, ["0000000001"])
            self.assertEqual(result.completed_ids, [])
            error_file_path = pdf_path / "0000000001.error"

            self.assertEqual(
                error_file_path.read_bytes(),
                b"forsendelsesportal.exceptions.InputDataMissingException: "
                b"Missing ODT file for PDF rendering 0000000001\n",
            )

    def test_render_pdf_success(self):
        with (
            patch(
                "forsendelsesportal.models.get_current_job", return_value=MagicMock()
            ) as mock_get_current_job,
            patch.object(ODTUtil, "to_pdf") as mock_to_pdf,
            patch.object(Redis, "scard", return_value=0),
        ):
            work_dir = TemporaryDirectory()
            work_path = Path(work_dir.name)
            odt_path = work_path / "0000000001.odt"
            odt_path.touch()
            try:
                pdf_file_path = work_path / "0000000001.pdf"
                pdf_file_path.write_bytes(b"Dummy data")
                mock_to_pdf.return_value = (work_path, {"0000000001": pdf_file_path})

                eskat_file = Path(work_dir.name) / "0000000001.eskat"
                eskat_file.write_bytes(
                    pickle.dumps({"registration_date": datetime.now()})
                )

                mock_get_current_job.return_value.meta = {"items": ["0000000001"]}

                result = self.job.render_pdf_chunk(
                    self.documentbatch1.pk,
                    1,
                    2026,
                    work_path,
                    connection_queue_name="pdf",
                )

                self.assertIsInstance(result, JobResult)
                self.assertIs(type(result.job_result_data), dict)
                pdf_file = work_path / "0000000001.pdf"
                self.assertTrue(pdf_file.is_file())
                self.assertEqual(pdf_file.read_bytes(), b"Dummy data")

                created_document: Document = Document.objects.order_by("-pk").first()
                self.assertIsNotNone(created_document)
                self.assertEqual(
                    result.job_result_data, {"0000000001": created_document.pk}
                )
                self.assertEqual(created_document.batch, self.documentbatch1)
                self.assertEqual(created_document.recipient_id, "0000000001")
                self.assertEqual(created_document.tax_year, 2026)
                self.assertFalse(created_document.error)
                document_pdf_path = (
                    Path(settings.MEDIA_ROOT) / created_document.document.name
                )
                self.assertEqual(document_pdf_path.read_bytes(), b"Dummy data")
            finally:
                odt_path.unlink()

    def test_render_pdf_success_monitor_created_document(self):
        with (
            patch(
                "forsendelsesportal.models.get_current_job", return_value=MagicMock()
            ) as mock_get_current_job,
            patch.object(ODTUtil, "to_pdf") as mock_to_pdf,
            patch.object(Redis, "scard", return_value=0),
        ):
            work_dir = TemporaryDirectory()
            work_path = Path(work_dir.name)
            odt_path = work_path / "0000000001.odt"
            odt_path.touch()
            try:
                pdf_file_path = work_path / "0000000001.pdf"
                pdf_file_path.write_bytes(b"Dummy data")
                mock_to_pdf.return_value = (work_path, {"0000000001": pdf_file_path})

                eskat_file = Path(work_dir.name) / "0000000001.eskat"
                eskat_file.write_bytes(
                    pickle.dumps({"registration_date": datetime.now()})
                )

                mock_get_current_job.return_value.meta = {"items": ["0000000001"]}

                document = Document.create(
                    batch=self.documentbatch1,
                    template=self.documentbatch1.template,
                    recipient_id="0000000001",
                    tax_year=2026,
                    eskat_registration_date=datetime.now(),
                    file_path=pdf_file_path,
                    version=None,
                )

                result = self.job.render_pdf_chunk(
                    self.documentbatch1.pk,
                    1,
                    2026,
                    work_path,
                    connection_queue_name="pdf",
                )

                self.assertIsInstance(result, JobResult)
                self.assertIs(type(result.job_result_data), dict)
                pdf_file = work_path / "0000000001.pdf"
                self.assertTrue(pdf_file.is_file())
                self.assertEqual(pdf_file.read_bytes(), b"Dummy data")

                created_document: Document = Document.objects.order_by("-pk").first()
                self.assertEqual(created_document.pk, document.pk)

            finally:
                odt_path.unlink()

    def test_render_pdf_fail(self):
        with (
            patch(
                "forsendelsesportal.models.get_current_job", return_value=MagicMock()
            ) as mock_get_current_job,
            patch.object(ODTUtil, "to_pdf") as mock_to_pdf,
            patch.object(Redis, "scard", return_value=0),
        ):
            work_dir = TemporaryDirectory()
            work_path = Path(work_dir.name)
            odt_path = work_path / "0000000001.odt"
            odt_path.touch()
            try:
                pdf_file_path = work_path / "0000000001.pdf"
                mock_to_pdf.return_value = (work_path, {"0000000001": pdf_file_path})

                eskat_file = Path(work_dir.name) / "0000000001.eskat"
                eskat_file.write_bytes(
                    pickle.dumps({"registration_date": datetime.now()})
                )

                mock_get_current_job.return_value.meta = {"items": ["0000000001"]}

                result = self.job.render_pdf_chunk(
                    self.documentbatch1.pk, 1, 2026, work_path
                )

                self.assertIsInstance(result, JobResult)
                self.assertEqual(result.completed_ids, [])
                self.assertEqual(result.failed_ids, ["0000000001"])
                self.assertIs(type(result.job_result_data), dict)
                error_file_path = work_path / "0000000001.error"

                self.assertEqual(
                    error_file_path.read_bytes(),
                    b"forsendelsesportal.exceptions.PdfRenderFailedException:"
                    b" Failed to render PDF for recipient id 0000000001\n",
                )
            finally:
                odt_path.unlink()

    def test_cleanup(self):
        dir = Path(TemporaryDirectory().name)
        dir.mkdir(exist_ok=True)
        subdir = dir / "foo"
        subdir.mkdir(exist_ok=True)
        subdirfile = dir / "foo" / "bar"
        subdirfile.touch(exist_ok=True)
        odt_key = f"shared:odt:{uuid4().hex}"
        connection = get_connection("monitor")
        connection.set(odt_key, b"test", ex=10 * 60 * 60)

        self.job.cleanup(self.documentbatch1.pk, dir, odt_key, "monitor")
        self.assertFalse(subdirfile.exists())
        self.assertFalse(subdir.exists())
        self.assertFalse(dir.exists())
        job: FillBatchJob = FillBatchJob.objects.get(batch=self.documentbatch1)
        self.assertTrue(job.complete)
        self.assertIsNone(connection.get(odt_key))

    def test_cleanup_only_tmpdir(self):
        dir = Path(TemporaryDirectory(dir="/app", delete=True).name)
        try:
            dir.mkdir(exist_ok=True)
            subdir = dir / "foo"
            subdir.mkdir(exist_ok=True)
            subdirfile = dir / "foo" / "bar"
            subdirfile.touch(exist_ok=True)
            self.job.cleanup(
                batch_pk=self.documentbatch1.pk, work_dir=dir, redis_odt_key=None
            )
            self.assertTrue(subdirfile.exists())
            self.assertTrue(subdir.exists())
            self.assertTrue(dir.exists())
            job: FillBatchJob = FillBatchJob.objects.get(batch=self.documentbatch1)
            self.assertTrue(job.complete)
        finally:
            shutil.rmtree(dir)

    def test_recipient_ids(self):
        with self.assertRaises(ValueError) as ctx:
            self.job.recipient_ids = ["0000000001,0000000002"]
        self.assertEqual(str(ctx.exception), "recipient_id may not contain comma")
        self.job.recipient_ids = ["0000000001", "0000000002"]

    def test_full_run(self):
        with (
            override_settings(
                ESKAT_LOAD_DUMMY=True,
                FIXTURES_FOLDER=TestCase.resources_dir,
                PITU={**BatchCreateJobTest.pitu_test_settings, "load_dummy": True},
            ),
            patch.object(ODTUtil, "render_single") as mock_render_odt,
            patch.object(ODTUtil, "to_pdf") as mock_to_pdf,
            override_settings(
                RQ_QUEUES={
                    "fetch_test": settings.REDIS,
                    "odt_test": settings.REDIS,
                    "pdf_test": settings.REDIS,
                    "monitor_test": settings.REDIS,
                }
            ),
        ):

            def render_odt(data, context, out_file: Path):
                out_file.write_bytes(b"Testdata")

            mock_render_odt.side_effect = render_odt

            def to_pdf(odt_path_map: Dict[str, Path], out_dir: Path | None = None):
                out_dir.mkdir(exist_ok=True)
                m = {}
                for i in range(1, 3):
                    id = str(i).zfill(10)
                    pdf_file_path = out_dir / f"{id}.pdf"
                    pdf_file_path.write_bytes(b"Dummy data")
                    m[id] = pdf_file_path
                return (out_dir, m)

            mock_to_pdf.side_effect = to_pdf

            try:
                connection = get_connection("fetch_test")
                self.job.run("fetch_test", "odt_test", "pdf_test", "monitor_test")
                worker = SimpleWorker(
                    [
                        django_rq.get_queue("fetch_test"),
                        django_rq.get_queue("odt_test"),
                        django_rq.get_queue("pdf_test"),
                    ],
                    connection=connection,
                )
                worker.work(burst=True)

                worker = SimpleWorker(
                    [
                        django_rq.get_queue("monitor_test"),
                    ],
                    connection=connection,
                )
                worker.work(burst=True)

                self.job.refresh_from_db()
                self.assertTrue(self.job.complete)
                self.assertTrue(
                    Document.objects.filter(recipient_id="0000000001").exists()
                )

                # Check at vi har ryddet op efter os
                set_keys = [
                    f"{self.job.set_key}:{suffix}"
                    for suffix in FillBatchJob.set_key_suffixes
                ]
                smembers_count: Dict[str, int] = {
                    key: connection.scard(key) for key in set_keys
                }
                for value in smembers_count.values():
                    self.assertEqual(value, 0, smembers_count)
            finally:
                pdf_path = Path("/tmp") / "0000000001.pdf"
                if pdf_path.is_dir():
                    pdf_path.rmdir()

    def test_full_run_10(self):
        with (
            override_settings(
                ESKAT_LOAD_DUMMY=True,
                FIXTURES_FOLDER=TestCase.resources_dir,
                PITU={**BatchCreateJobTest.pitu_test_settings, "load_dummy": True},
                RQ_QUEUES={
                    "fetch_test": settings.REDIS,
                    "odt_test": settings.REDIS,
                    "pdf_test": settings.REDIS,
                    "monitor_test": settings.REDIS,
                },
            ),
            patch.object(ODTUtil, "render_single") as mock_render_odt,
            patch.object(ODTUtil, "to_pdf") as mock_to_pdf,
        ):
            self.job.recipient_ids = [str(i).zfill(10) for i in range(1, 11)]

            def render_odt(data, context, out_file: Path):
                out_file.write_bytes(b"Testdata")

            mock_render_odt.side_effect = render_odt

            pdf_path = Path("/tmp") / f"batch_{self.documentbatch1.pk}"
            pdf_path.mkdir(exist_ok=True)
            try:
                m = {}
                for i in range(1, 11):
                    id = str(i).zfill(10)
                    pdf_file_path = pdf_path / f"{id}.pdf"
                    pdf_file_path.write_bytes(b"Dummy data")
                    m[id] = pdf_file_path

                mock_to_pdf.return_value = (pdf_path, m)

                connection = get_connection("fetch_test")
                self.job.run("fetch_test", "odt_test", "pdf_test", "monitor_test")
                worker = SimpleWorker(
                    [
                        django_rq.get_queue("fetch_test"),
                        django_rq.get_queue("odt_test"),
                        django_rq.get_queue("pdf_test"),
                    ],
                    connection=connection,
                )
                worker.work(burst=True)

                worker = SimpleWorker(
                    [
                        django_rq.get_queue("monitor_test"),
                    ],
                    connection=connection,
                )
                worker.work(burst=True)
                self.job.refresh_from_db()
                self.assertTrue(self.job.complete)
            finally:
                if pdf_path.is_dir():
                    pdf_path.rmdir()

    def test_cleanup_command(self):
        with (
            override_settings(
                FIXTURES_FOLDER=TestCase.resources_dir,
                RQ_QUEUES={
                    "fetch_test": settings.REDIS,
                    "odt_test": settings.REDIS,
                    "pdf_test": settings.REDIS,
                    "monitor_test": settings.REDIS,
                },
            ),
        ):
            connection = get_connection("fetch_test")
            key = self.job.set_key + ":" + FillBatchJob.TYPE_DAFO + ":" + "completed"
            connection.sadd(
                self.job.set_key + ":" + FillBatchJob.TYPE_DAFO + ":" + "completed", 1
            )
            self.assertEqual(connection.smembers(key), {b"1"})
            with override_settings(REDIS_CLEANUP_SECONDS=0):
                call_command("job_cleanup")
                self.assertEqual(len(connection.smembers(key)), 0)


class BatchDetailViewTest(DocumentTestMixin, ViewTestMixin, TestCase):
    view_class = DocumentBatchDetailView

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        id = cls.documentbatch1.pk
        cls.job: FillBatchJob = FillBatchJob.objects.create(
            batch=cls.documentbatch1,
            tax_year=2026,
            recipient_id_list="0000000001,0000000002",
            progress_data={
                f"rq:ctx:{id}:failed": 1,
                f"rq:ctx:{id}:pending": 0,
                f"rq:ctx:{id}:completed": 1,
                f"rq:ctx:{id}:odt:failed": 1,
                f"rq:ctx:{id}:pdf:failed": 1,
                f"rq:ctx:{id}:dafo:failed": 1,
                f"rq:ctx:{id}:odt:pending": 1,
                f"rq:ctx:{id}:pdf:pending": 1,
                f"rq:ctx:{id}:dafo:pending": 0,
                f"rq:ctx:{id}:eskat:failed": 1,
                f"rq:ctx:{id}:eskat:pending": 0,
                f"rq:ctx:{id}:odt:completed": 0,
                f"rq:ctx:{id}:pdf:completed": 0,
                f"rq:ctx:{id}:cleanup:failed": 0,
                f"rq:ctx:{id}:dafo:completed": 1,
                f"rq:ctx:{id}:cleanup:pending": 0,
                f"rq:ctx:{id}:eskat:completed": 1,
                f"rq:ctx:{id}:cleanup:completed": 0,
            },
        )

    def view_get(self, user):
        params = {"pk": self.documentbatch1.pk}
        return self.request_get(
            user, reverse("forsendelsesportal:batch_view", kwargs=params), kwargs=params
        )

    def test_context_data(self):
        view, response = self.view_get(self.admin_user)
        context = response.context_data
        self.assertEqual(context["object"], self.documentbatch1)
        self.assertEqual(context["documentbatch"], self.documentbatch1)
        print(context)
        self.assertEqual(context["job_data"]["batch_pk"], self.documentbatch1.pk)
        self.assertEqual(
            context["job_data"]["set_key"], f"rq:ctx:{self.documentbatch1.pk}"
        )
        self.assertEqual(
            context["job_data"]["create"]["progress_data"], self.job.progress_data
        )
        self.assertEqual(
            context["job_data"]["document_id_map"],
            {self.document1.recipient_id: self.document1.pk},
        )

    def test_no_job(self):
        # Test display of a batch with no creation job
        self.job.delete()
        view, response = self.view_get(self.admin_user)
        context = response.context_data
        self.assertEqual(context["object"], self.documentbatch1)
        self.assertEqual(context["documentbatch"], self.documentbatch1)
        self.assertEqual(context["job_data"]["batch_pk"], self.documentbatch1.pk)
        self.assertTrue("set_key" in context["job_data"])
        self.assertFalse("progress_data" in context["job_data"]["create"])
        self.assertEqual(
            context["job_data"]["document_id_map"],
            {self.document1.recipient_id: self.document1.pk},
        )

    def test_eboks_job(self):
        EboksSendJob.objects.create(
            batch=self.documentbatch1,
            creation_job=self.job,
            recipient_id_list=self.job.recipient_id_list,
        )
        view, response = self.view_get(self.admin_user)
        context = response.context_data
        self.assertTrue("progress_data" in context["job_data"]["send"])
        self.assertEqual(
            context["job_data"]["send"]["total_counts"],
            {"total": 2, "eboks": 2, "eboks-cleanup": 1},
        )


class DocumentBatchIdMapViewTest(DocumentTestMixin, ViewTestMixin, TestCase):
    view_class = DocumentBatchIdMapView

    def view_get(self, user):
        params = {"pk": self.documentbatch1.pk}
        return self.request_get(
            user,
            reverse("forsendelsesportal:batch_id_map", kwargs=params),
            kwargs=params,
        )

    def test_get(self):
        view, response = self.view_get(self.admin_user)
        self.assertEqual(
            json.loads(response.getvalue()),
            {
                "completed_ids": {self.document1.recipient_id: self.document1.pk},
                "failed_ids": {},
            },
        )


class DocumentBatchEboksSendViewTest(DocumentTestMixin, ViewTestMixin, TestCase):
    view_class = DocumentBatchEboksSendView

    def view_post(self, user, data):
        params = {"pk": self.documentbatch1.pk}
        return self.request_post(
            user,
            reverse("forsendelsesportal:batch_eboks", kwargs=params),
            data,
            **params,
        )

    def test_already_running(self):
        EboksSendJob.objects.create(
            batch=self.documentbatch1,
            complete=False,
            creation_job=FillBatchJob.objects.create(
                batch=self.documentbatch1, tax_year=2026
            ),
        )
        view, response = self.view_post(self.admin_user, None)
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            response.getvalue(),
            b'{"error": "Running eboks job for this batch already exists"}',
        )

    def test_run(self):
        with patch.object(EboksSendJob, "run") as mock_run:
            FillBatchJob.objects.create(batch=self.documentbatch1, tax_year=2026)
            view, response = self.view_post(self.admin_user, None)
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(response, JsonResponse)
            self.assertEqual(response.getvalue(), b'{"message": "Job started"}')
            mock_run.assert_called()

    def test_run_no_create_job(self):
        with patch.object(EboksSendJob, "run") as mock_run:
            view, response = self.view_post(self.admin_user, None)
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(response, JsonResponse)
            self.assertEqual(response.getvalue(), b'{"message": "Job started"}')
            mock_run.assert_called()


class DocumentBatchSubmitForApprovalFlowTest(
    DocumentTestMixin, ViewTestMixin, TestCase
):
    view_class = DocumentBatchSubmitForApprovalView

    def test_model_submit_for_approval(self):

        # Submit with incorrect user
        with self.assertRaises(CannotSubmitException) as ctx:
            self.documentbatch1.submit_for_approval(self.editor_user, False)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} cannot be "
            f"submitted by user editor",
        )

        # Submit with correct user
        self.documentbatch1.submit_for_approval(self.sender_user, False)
        self.assertEqual(self.documentbatch1.submitted_by_id, self.sender_user.id)

        # Submit when already submitted
        with self.assertRaises(AlreadySubmittedException) as ctx:
            self.documentbatch1.submit_for_approval(self.sender_user, False)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} is already "
            f"submitted for approval",
        )

        # Revoke with incorrect user
        with self.assertRaises(CannotRevokeException) as ctx:
            self.documentbatch1.submit_for_approval(self.editor_user, True)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} cannot be "
            f"revoked by user {self.editor_user.username}",
        )

        # Revoke with correct user
        self.documentbatch1.submit_for_approval(self.sender_user, True)
        self.assertIsNone(self.documentbatch1.submitted_by_id)

        # Revoke when already revoked
        with self.assertRaises(CannotRevokeException) as ctx:
            self.documentbatch1.submit_for_approval(self.sender_user, True)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} was not submitted "
            f"for approval, cannot revoke",
        )

    def view_post(self, user, data):
        params = {"pk": self.documentbatch1.pk}
        return self.request_post(
            user,
            reverse("forsendelsesportal:batch_submit_for_approval", kwargs=params),
            data,
            **params,
        )

    def test_view_submit_for_approval(self):
        view, response = self.view_post(self.sender_user, {"submit_for_approval": 1})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            json.loads(response.getvalue()), {"message": "Submitted for approval"}
        )
        self.documentbatch1.refresh_from_db()
        self.assertEqual(self.documentbatch1.submitted_by_id, self.sender_user.id)

        view, response = self.view_post(self.sender_user, {"submit_for_approval": 1})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            json.loads(response.getvalue()),
            {"message": "Already submitted for approval"},
        )
        self.documentbatch1.refresh_from_db()
        self.assertEqual(self.documentbatch1.submitted_by_id, self.sender_user.id)

        view, response = self.view_post(self.editor_user, {"revoke": 1})
        self.assertEqual(response.status_code, 403)
        self.documentbatch1.refresh_from_db()
        self.assertEqual(self.documentbatch1.submitted_by_id, self.sender_user.id)

        view, response = self.view_post(self.sender_user, {"revoke": 1})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            json.loads(response.getvalue()),
            {"message": "Submission for approval revoked"},
        )
        self.documentbatch1.refresh_from_db()
        self.assertIsNone(self.documentbatch1.submitted_by_id)

        view, response = self.view_post(self.sender_user, {"revoke": 1})
        self.assertEqual(response.status_code, 409)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            json.loads(response.getvalue()),
            {
                "message": f"DocumentBatch {self.documentbatch1.pk} "
                f"was not submitted for approval, cannot revoke"
            },
        )
        self.documentbatch1.refresh_from_db()
        self.assertIsNone(self.documentbatch1.submitted_by_id)


class DocumentBatchApprovalFlowTest(DocumentTestMixin, ViewTestMixin, TestCase):
    view_class = DocumentBatchApprovalView

    def test_model_approve(self):

        # Approve when not submitted
        with self.assertRaises(CannotApproveException) as ctx:
            self.documentbatch1.approve(self.approver_user, False)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} was not submitted "
            f"for approval, cannot approve",
        )

        # Submit
        self.documentbatch1.submitted_by = self.sender_user

        # Approve with incorrect user
        with self.assertRaises(CannotApproveException) as ctx:
            self.documentbatch1.approve(self.sender_user, False)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} cannot be "
            f"approved by user {self.sender_user.username}",
        )

        # Approve with correct user
        self.documentbatch1.approve(self.approver_user, False)
        self.assertEqual(self.documentbatch1.approved_by_id, self.approver_user.id)

        # Approve when already approved
        with self.assertRaises(AlreadyApprovedException) as ctx:
            self.documentbatch1.approve(self.approver_user, False)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} is already approved",
        )

        # Revoke with incorrect user
        with self.assertRaises(CannotRevokeException) as ctx:
            self.documentbatch1.approve(self.sender_user, True)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} cannot be revoked "
            f"by user {self.sender_user.username}",
        )

        # Revoke with correct user
        self.documentbatch1.approve(self.approver_user, True)
        self.assertIsNone(self.documentbatch1.approved_by_id)

        # Revoke when already revoked
        with self.assertRaises(CannotRevokeException) as ctx:
            self.documentbatch1.approve(self.approver_user, True)
        self.assertEqual(
            ctx.exception.message,
            f"DocumentBatch {self.documentbatch1.pk} was not approved, cannot revoke",
        )

    def view_post(self, user, data):
        params = {"pk": self.documentbatch1.pk}
        return self.request_post(
            user,
            reverse("forsendelsesportal:batch_approve", kwargs=params),
            data,
            **params,
        )

    def test_view_approve(self):

        # Approve when not submitted
        view, response = self.view_post(self.approver_user, {"approve": 1})
        self.assertEqual(response.status_code, 409)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            json.loads(response.getvalue()),
            {
                "message": f"DocumentBatch {self.documentbatch1.pk} "
                f"was not submitted for approval, cannot approve"
            },
        )

        # Submit
        self.documentbatch1.submitted_by = self.sender_user
        self.documentbatch1.save()

        # Approve with incorrect user
        view, response = self.view_post(self.sender_user, {"revoke": 1})
        self.assertEqual(response.status_code, 403)
        self.documentbatch1.refresh_from_db()
        self.assertIsNone(self.documentbatch1.approved_by_id)

        # Approve with correct user
        view, response = self.view_post(self.approver_user, {"approve": 1})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(json.loads(response.getvalue()), {"message": "Approved"})
        self.documentbatch1.refresh_from_db()
        self.assertEqual(self.documentbatch1.approved_by_id, self.approver_user.id)

        # Approve when already approved
        view, response = self.view_post(self.approver_user, {"approve": 1})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            json.loads(response.getvalue()), {"message": "Already approved"}
        )
        self.documentbatch1.refresh_from_db()
        self.assertEqual(self.documentbatch1.approved_by_id, self.approver_user.id)

        # Revoke with incorrect user
        view, response = self.view_post(self.sender_user, {"revoke": 1})
        self.assertEqual(response.status_code, 403)
        self.documentbatch1.refresh_from_db()
        self.assertEqual(self.documentbatch1.approved_by_id, self.approver_user.id)

        # Revoke with correct user
        view, response = self.view_post(self.approver_user, {"revoke": 1})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            json.loads(response.getvalue()), {"message": "Approval revoked"}
        )
        self.documentbatch1.refresh_from_db()
        self.assertIsNone(self.documentbatch1.approved_by_id)

        # Revoke when already revoked
        view, response = self.view_post(self.approver_user, {"revoke": 1})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, JsonResponse)
        self.assertEqual(
            json.loads(response.getvalue()),
            {
                "message": f"DocumentBatch {self.documentbatch1.pk} was not "
                f"approved, cannot revoke"
            },
        )
        self.documentbatch1.refresh_from_db()
        self.assertIsNone(self.documentbatch1.approved_by_id)


class DocumentBatchEboksTitleViewTest(
    DocumentTestMixin, ViewTestMixin, ParametrizedTestCase, TestCase
):
    view_class = DocumentBatchEboksTitleView

    def view_post(self, user, data):
        params = {"pk": self.documentbatch1.pk}
        return self.request_post(
            user,
            reverse("forsendelsesportal:batch_title", kwargs=params),
            data,
            **params,
        )

    def test_update(self):
        view, response = self.view_post(self.admin_user, {"eboks_title": "TestTitle"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'{"message": "Title updated"}')
        self.documentbatch1.refresh_from_db()
        self.assertEqual(self.documentbatch1.eboks_title, "TestTitle")

    @parametrize(
        "username",
        [
            ("admin",),
            ("caseworker",),
            ("approver",),
            ("sender",),
        ],
    )
    def test_has_access(self, username):
        view, response = self.view_post(
            User.objects.get(username=username), {"eboks_title": "TestTitle"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'{"message": "Title updated"}')

    @parametrize(
        "username",
        [
            ("reader",),
            ("editor",),
        ],
    )
    def test_has_no_access(self, username):
        view, response = self.view_post(
            User.objects.get(username=username), {"eboks_title": "TestTitle"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.content, b"")
