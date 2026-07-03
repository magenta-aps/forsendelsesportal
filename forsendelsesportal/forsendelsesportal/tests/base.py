from io import BytesIO
from typing import Any, Tuple

from django.core.exceptions import PermissionDenied
from django.core.files.base import File
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseForbidden,
    HttpResponseNotFound,
)
from django.test import RequestFactory
from django.test import TestCase as TestCaseBase
from django.test import override_settings
from django.utils import timezone
from django.views.generic import TemplateView
from login.models import User

from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentStatus,
    DocumentType,
    Template,
)

TEST_STORAGE = "/tmp/storage-test"


@override_settings(MEDIA_ROOT=TEST_STORAGE)
class TestCase(TestCaseBase):
    pass


class TemplateTestMixin:

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.template1 = Template.objects.create(
            type=DocumentType.FINAL_SETTLEMENT,
            template_file=File(
                BytesIO("Årsopgørelse".encode("utf-8")), name="template.odt"
            ),
            modification_time=timezone.now(),
        )
        cls.template2 = Template.objects.create(
            type=DocumentType.TAX_CARD,
            template_file=File(
                BytesIO("Skattekort".encode("utf-8")), name="template.odt"
            ),
            modification_time=timezone.now(),
        )
        cls.template3 = Template.objects.create(
            type=DocumentType.INFORMATION_LETTER,
            template_file=File(
                BytesIO("Informationsbrev".encode("utf-8")), name="template.odt"
            ),
            modification_time=timezone.now(),
        )
        cls.template4 = Template.objects.create(
            type=DocumentType.ADVANCE_TAX_REGISTRATON,
            template_file=File(
                BytesIO("Forskudsopgørelse".encode("utf-8")), name="template.odt"
            ),
            modification_time=timezone.now(),
        )
        cls.template5 = Template.objects.create(
            type=DocumentType.TAX_RETURN,
            template_file=File(
                BytesIO("Selvangivelse".encode("utf-8")), name="template.odt"
            ),
            modification_time=timezone.now(),
        )


class DocumentBatchTestMixin(TemplateTestMixin):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.documentbatch1 = DocumentBatch.objects.create(
            sent_date=None,
            template=cls.template1,
        )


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


class ViewTestMixin:

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.request_factory = RequestFactory()

    def view(self, user: User, path: str = "", **params: Any) -> TemplateView:
        request = self.request_factory.get(path, data=params)
        request.user = user
        view = self.view_class()
        view.setup(request, **params)
        return view

    def request_get(
        self, user: User = None, path: str = "", **params: Any
    ) -> Tuple[TemplateView, HttpResponse]:
        view = self.view(user, path, **params)
        try:
            response = view.dispatch(view.request, **params)
        except Http404:
            response = HttpResponseNotFound()
        except PermissionDenied:
            response = HttpResponseForbidden()
        return view, response

    @staticmethod
    def html_table_to_list(soup_element):
        return [
            [
                list(filter(lambda x: x, [item.strip() for item in cell.strings]))
                for cell in row.find_all(["td", "th"])
            ]
            for row in soup_element.find_all("tr")
        ]
