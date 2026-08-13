from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forsendelsesportal.models import Document, Template
from forsendelsesportal.tests.base import DocumentBatchTestMixin, TestCase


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
