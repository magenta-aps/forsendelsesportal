import json
import os
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, Tuple
from unittest.mock import MagicMock

from channels.auth import AuthMiddlewareStack
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AbstractUser, AnonymousUser, Group
from django.core.exceptions import PermissionDenied
from django.core.files.base import File
from django.core.management import call_command
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseBase,
    HttpResponseForbidden,
    HttpResponseNotFound,
)
from django.test import RequestFactory
from django.test import TestCase as TestCaseBase
from django.test import override_settings
from django.views.generic import TemplateView
from login.models import User

from forsendelsesportal.clients import EskatClient
from forsendelsesportal.data import (
    DafoPerson,
    EskatAdvanceTaxRegistration,
    EskatAdvanceTaxRegistrationCvrItem,
    EskatTaxCard,
)
from forsendelsesportal.models import (
    Document,
    DocumentBatch,
    DocumentStatus,
    DocumentType,
    Template,
)
from forsendelsesportal.routing import websocket_urlpatterns

TEST_STORAGE = "/tmp/storage-test"


@override_settings(MEDIA_ROOT=TEST_STORAGE)
class TestCase(TestCaseBase):

    resources_dir = Path(os.path.dirname(__file__)) / "resources"

    @classmethod
    def create_storage_dir(cls):
        os.makedirs(TEST_STORAGE, exist_ok=True)


class TemplateTestMixin:

    resources_dir = Path(os.path.dirname(__file__)) / "resources"

    @classmethod
    def testresource_path(cls) -> Path:
        return cls.resources_dir / "templates" / "template.odt"

    @classmethod
    def testresource_data(cls) -> bytes:
        return cls.testresource_path().read_bytes()

    @classmethod
    def create_template_with_versions(
        cls,
        content_base: str,
        versions: int,
        name: str,
    ) -> Template:
        if versions < 1:
            raise ValueError()
        template: Template = Template(
            name=name,
            type=DocumentType.TAX_CARD,
        )
        for i in range(versions):
            template.set_template_file(cls.resources_dir / "templates" / "template.odt")
            template.save()
        return template

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.template1 = cls.create_template_with_versions("Skattekort", 3, "Skattekort")

        cls.template2 = Template.objects.create(
            name="Årsopgørelse",
            type=DocumentType.FINAL_SETTLEMENT,
            template_file=File(
                BytesIO("Årsopgørelse".encode("utf-8")), name="template.odt"
            ),
        )
        cls.template3 = Template.objects.create(
            name="Informationsbrev",
            type=DocumentType.INFORMATION_LETTER,
            template_file=File(
                BytesIO("Informationsbrev".encode("utf-8")), name="template.odt"
            ),
        )
        cls.template4: Template = Template.objects.create(
            name="Forskudsopgørelse",
            type=DocumentType.ADVANCE_TAX_REGISTRATION,
            template_file=File(
                BytesIO("Forskudsopgørelse".encode("utf-8")), name="template.odt"
            ),
        )
        cls.template5 = Template.objects.create(
            name="Selvangivelse",
            type=DocumentType.TAX_RETURN,
            template_file=File(
                BytesIO("Selvangivelse".encode("utf-8")), name="template.odt"
            ),
        )


class DocumentBatchTestMixin(TemplateTestMixin):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.documentbatch1: DocumentBatch = DocumentBatch.objects.create(
            sent_date=None,
            template=cls.template1,
            template_version=cls.template1.version_count,
        )
        cls.documentbatch4: DocumentBatch = DocumentBatch.objects.create(
            sent_date=None,
            template=cls.template4,
            template_version=cls.template4.version_count,
        )


class DocumentTestMixin(DocumentBatchTestMixin):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.testdata1 = b"This is a test"
        cls.document1: Document = Document.objects.create(
            status=DocumentStatus.GENERATED,
            document=File(BytesIO(cls.testdata1), name="test.pdf"),
            batch=cls.documentbatch1,
            tax_year=2026,
            recipient_id="0000000001",
        )


class ViewTestMixin:

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.request_factory = RequestFactory()
        cls.admin_user = User.objects.create(username="admin", is_superuser=True)
        cls.admin_user.is_verified = lambda: True

        call_command("create_groups")

        cls.reader_user = User.objects.create(username="reader")
        cls.reader_user.groups.add(Group.objects.get(name="reader"))
        cls.reader_user.is_verified = lambda: True

        cls.caseworker_user = User.objects.create(username="caseworker")
        cls.caseworker_user.groups.add(Group.objects.get(name="caseworker"))
        cls.caseworker_user.is_verified = lambda: True

        cls.editor_user = User.objects.create(username="editor")
        cls.editor_user.groups.add(Group.objects.get(name="editor"))
        cls.editor_user.is_verified = lambda: True

        cls.administrator_user = User.objects.create(username="administrator")
        cls.administrator_user.groups.add(Group.objects.get(name="administrator"))
        cls.administrator_user.is_verified = lambda: True

        cls.sender_user = User.objects.create(username="sender")
        cls.sender_user.groups.add(Group.objects.get(name="mass_sender"))
        cls.sender_user.is_verified = lambda: True

        cls.approver_user = User.objects.create(username="approver")
        cls.approver_user.groups.add(Group.objects.get(name="approver"))
        cls.approver_user.is_verified = lambda: True

    def view(
        self,
        user: User,
        path: str = "",
        query: Dict[str, Any] | None = None,
        **params: Any,
    ) -> TemplateView:
        request = self.request_factory.get(path, query_params=query)
        request.user = user
        view = self.view_class()
        view.setup(request, **params)
        return view

    def request_get(
        self,
        user: User = None,
        path: str = "",
        query: Dict[str, Any] | None = None,
        kwargs: Dict[str, Any] | None = None,
    ) -> Tuple[TemplateView, HttpResponseBase]:
        if kwargs is None:
            kwargs = {}
        view = self.view(user, path, query=query, **kwargs)
        try:
            response = view.dispatch(view.request, **kwargs)
        except Http404:
            response = HttpResponseNotFound()
        except PermissionDenied:
            response = HttpResponseForbidden()
        return view, response

    def request_post(
        self,
        user: User = None,
        path: str = "",
        data: Dict[str, Any] | None = None,
        **params: Any,
    ) -> Tuple[TemplateView, HttpResponse]:
        if data is None:
            data = {}
        request = self.request_factory.post(path, data)
        request.user = user
        if not hasattr(request, "_messages"):
            request._messages = MagicMock()
        view = self.view_class()
        view.setup(request, **params)
        try:
            response = view.dispatch(request, **data)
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


class EskatTestMixin:
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.eskat_client = EskatClient.from_settings()
        cls.taxcard_data = []
        cls.advance_tax_data = []
        cls.advance_tax_cvr_data = []
        eskat_path = cls.resources_dir / "eskat"
        for subfolder_path in eskat_path.iterdir():
            for filename, destination in (
                ("taxcard.json", cls.taxcard_data),
                ("taxadvance.json", cls.advance_tax_data),
                ("taxadvancecvr.json", cls.advance_tax_cvr_data),
            ):
                filepath = subfolder_path / filename
                if filepath.is_file():
                    with filepath.open("r") as fp:
                        response = json.load(fp)
                    destination.extend(response["data"])

    def get_taxreport(self, cpr: str, tax_year: int) -> EskatTaxCard | None:
        try:
            return EskatTaxCard.from_dict(
                next(
                    filter(
                        lambda x: x["cprnumber"] == cpr and x["taxYear"] == tax_year,
                        self.taxcard_data,
                    )
                )
            )
        except StopIteration:
            return None

    def get_advance_tax_registration(
        self, cpr: str, tax_year: int
    ) -> EskatAdvanceTaxRegistration | None:
        try:
            tax_advance = EskatAdvanceTaxRegistration.from_dict(
                next(
                    filter(
                        lambda x: x["cprnumber"] == cpr and x["taxYear"] == tax_year,
                        self.advance_tax_data,
                    )
                )
            )
            tax_advance._cvr_relations = [
                EskatAdvanceTaxRegistrationCvrItem.from_dict(item)
                for item in self.advance_tax_cvr_data
                if item["cprnumber"] == cpr
            ]
            return tax_advance
        except StopIteration:
            return None


class DafoTestMixin:

    pitu_test_settings = {
        "certificate": "test_cert",
        "private_key": "test_key",
        "root_ca": "test_ca",
        "client_header": "test_header",
        "base_url": "test_url",
        "cpr_service": "PITU:TEST:CPR",
        "cpr_path": "{cpr}",
        "cvr_service": "PITU:TEST:CVR",
        "cvr_path": "{cvr}",
    }

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.dafo_person_data = {}
        dafo_path = cls.resources_dir / "dafo"
        for filepath in dafo_path.iterdir():
            if filepath.is_file():
                with filepath.open("r") as fp:
                    response = json.load(fp)
                cls.dafo_person_data[filepath.stem] = response

    def get_person(self, cpr: str):
        return DafoPerson.from_dict(self.dafo_person_data[cpr])


class WebsocketTestMixin:

    async def get_communicator(
        self, user: AbstractUser | AnonymousUser, path: str
    ) -> WebsocketCommunicator:
        # This is the same definition as in `forsendelsesportal.project.asgi`,
        # but without the `AllowedHostsOriginValidator`, etc.
        application = AuthMiddlewareStack(URLRouter(websocket_urlpatterns))
        communicator = WebsocketCommunicator(application, path)
        communicator.scope["user"] = user
        return communicator
