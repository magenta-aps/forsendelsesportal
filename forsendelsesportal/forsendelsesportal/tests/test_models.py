from io import BytesIO

from django.core.files.base import File
from django.utils import timezone

from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentStatus,
    DocumentType,
    Template,
)
from forsendelsesportal.tests.base import TestCase


class TemplateTestMixin:

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.template1 = Template.objects.create(
            type=DocumentType.FINAL_SETTLEMENT,
            template_file=File(BytesIO(b"This is a template"), name="template.odt"),
            modification_time=timezone.now(),
        )


class TemplateTest(TemplateTestMixin, TestCase):
    pass


class DocumentBatchTestMixin(TemplateTestMixin):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.documentbatch1 = DocumentBatch.objects.create(
            sent_date=None,
            template=cls.template1,
        )


class DocumentBatchTest(DocumentBatchTestMixin, TestCase):
    pass


class DocumentTestMixin(DocumentBatchTestMixin):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.testdata1 = b"This is a test"
        cls.document1 = Document.objects.create(
            status=DocumentStatus.GENERATED,
            document=File(BytesIO(cls.testdata1), name="test.pdf"),
            batch=cls.documentbatch1,
            tax_year=2026,
        )


class DocumentTest(DocumentTestMixin, TestCase):

    def test_checksum(self):
        self.assertEqual(
            self.document1.file_checksum,
            b"\xc7\xbe\x1e\xd9\x02\xfb\x8d\xd4\xd4\x89\x97\xc6E/]~P"
            b"\x9f\xbc\xdb\xe2\x80\x8b\x16\xbc\xf4\xed\xceL\x07\xd1N",
        )
