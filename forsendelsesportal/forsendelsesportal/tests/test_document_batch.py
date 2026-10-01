from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode

from bs4 import BeautifulSoup
from django.urls import reverse

from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentType,
    Template,
)
from forsendelsesportal.tests.base import (
    DocumentBatchTestMixin,
    DocumentTestMixin,
    TemplateTestMixin,
    TestCase,
    ViewTestMixin,
)
from forsendelsesportal.views import (
    DocumentBatchCreateView,
    DocumentBatchListView,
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
                {"0000000001": {"foo": "bar"}, "0000000002": {"foo": "bat"}},
                self.documentbatch1.template_version,
            )
            mock_set_document.assert_called_with(temp_fullpath)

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
        view, response = self.view_post(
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
