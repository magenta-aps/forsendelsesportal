# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

import json
import re
from decimal import Decimal
from io import TextIOBase
from math import ceil
from threading import current_thread
from typing import Any, List
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from requests import HTTPError, Request, Response, Session

from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.data import EskatAdvanceTaxRegistration, EskatTaxCard
from forsendelsesportal.exceptions import (
    EskatMultipleObjectsReturned,
    FetchFailedException,
    NotFoundException,
)
from forsendelsesportal.models import DocumentType
from forsendelsesportal.tests.base import EskatTestMixin, TestCase


def make_response(status_code: int, content: str | dict, url="https://localhost"):
    if isinstance(content, dict):
        content = json.dumps(content)
    response = Response()
    response.status_code = status_code
    response._content = content.encode("utf-8")
    response.request = Request("GET", url).prepare()
    return response


def cast_int(i):
    if i is None:
        return None
    return int(i)


@override_settings(
    ESKAT_LOAD_DUMMY=False,
    ESKAT_BASE_URL="https://eskattest/eTaxCommonDataApi",
    ESKAT_USERNAME="testuser",
    ESKAT_PASSWORD="testpass",
    ESKAT_VERIFY=False,
)
class EskatTest(TestCase):

    def test_from_settings(self):
        client = EskatClient.from_settings()
        self.assertEqual(client.base_url, "https://eskattest/eTaxCommonDataApi")
        self.assertEqual(client.username, "testuser")
        self.assertEqual(client.password, "testpass")

    @override_settings(ESKAT_BASE_URL=None, ESKAT_LOAD_DUMMY=False)
    def test_from_settings_missing_eskat_url(self):
        with self.assertRaises(ImproperlyConfigured):
            EskatClient.from_settings()

    def test_get_session(self):
        client = EskatClient.from_settings()

        thread_name = current_thread().name

        self.assertNotIn(thread_name, client.sessions)
        client.get_session()
        self.assertIn(thread_name, client.sessions)

        # Validate that the sessions dict is unchanged when calling the function a
        # second time
        ID = id(client.sessions)
        sessions = client.sessions
        client.get_session()
        self.assertEqual(ID, id(client.sessions))
        self.assertEqual(sessions, client.sessions)

    def test_unpack(self):
        client = EskatClient.from_settings()

        responses = [
            None,
            {"data": None},
            {"data": [1, 2]},
            {"data": {"item1": 3, "item2": 4}},
            {"data": (5, 6)},
        ]

        unpacked_responses = list(client.unpack(responses))

        self.assertIn(1, unpacked_responses)
        self.assertIn(2, unpacked_responses)
        self.assertIn(3, unpacked_responses[2].values())
        self.assertIn(4, unpacked_responses[2].values())
        self.assertNotIn(5, unpacked_responses)
        self.assertNotIn(6, unpacked_responses)

    def test_get(self):
        client = EskatClient.from_settings()
        with patch.object(
            Session,
            "get",
            return_value=make_response(200, {"data": "foobar"}),
        ) as mock_get:
            response = client.get("/api/test")
            mock_get.assert_called_with(
                "https://eskattest/eTaxCommonDataApi/api/test",
            )
            self.assertEqual(response, {"data": "foobar"})


class BaseTestCase(TestCase):
    class OutputWrapper(TextIOBase):

        def __init__(self, out, ending="\n"):
            self._out = out
            self.ending = ending

        def write(self, msg="", style_func=None, ending=None):
            pass

    @staticmethod
    def filter_data(items: List[dict], year: int | None, typ: str) -> List[dict]:
        if typ.isdigit():
            items = filter(lambda item: item["cprnumber"] == typ, items)
        if year is not None:
            items = filter(lambda item: item["taxYear"] == year, items)
        return list(items)

    @staticmethod
    def slice_data(
        items: List[Any], typ: str, chunk: int, chunk_size: int
    ) -> List[Any]:
        if typ == "chunks/all":
            return items[(chunk - 1) * chunk_size : (chunk) * chunk_size]
        return items


@override_settings(
    ESKAT_LOAD_DUMMY=False,
    ESKAT_BASE_URL="https://eskattest/eTaxCommonDataApi",
    ESKAT_USERNAME="testuser",
    ESKAT_PASSWORD="testpass",
    ESKAT_VERIFY=False,
    FIXTURES_FOLDER=TestCase.resources_dir,
)
class TaxCardTest(EskatTestMixin, BaseTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.eskat_client = EskatClient.from_settings()

    def taxcard_testdata(self, url):
        match = re.match(
            r"https://eskattest/eTaxCommonDataApi/api/taxcard/get"
            r"/(?P<type>\d+)"
            r"(?:/(?P<year>\d+))?"
            r"(?:\?(?P<params>.*))?",
            url,
        )
        t = match.group("type")
        year = cast_int(match.group("year"))
        params = parse_qs(match.group("params")) if match.group("params") else {}
        chunk = int(params.get("chunk", [1])[0])
        chunk_size = int(params.get("chunkSize", [20])[0])
        items = self.filter_data(self.taxcard_data, year, t)
        total_items = len(items)
        items = self.slice_data(items, t, chunk, chunk_size)
        #
        # # Eskat sometimes does this, and we need to check the code that compensates
        # if len(items) == 1:
        #     items = items[0]

        return make_response(
            200,
            {
                "data": items,
                "message": "string",
                "chunk": chunk,
                "chunkSize": chunk_size,
                "totalChunks": ceil(total_items / chunk_size),
                "totalRecordsInChunks": total_items,
            },
        )

    def get_tax_card(self, year=2024, cpr=None) -> EskatTaxCard:
        return self.eskat_client.get_taxcard(year, cpr)

    def test_get_annual_income_by_cpr_year(self):
        with patch.object(Session, "get", side_effect=self.taxcard_testdata):
            data = self.get_tax_card(2026, cpr="0000000001")
            self.assertEqual(data.cpr, "0000000001")
            self.assertEqual(data.tax_year, 2026)

            data = self.get_tax_card(2026, cpr="0000000002")
            self.assertEqual(data.cpr, "0000000002")
            self.assertEqual(data.tax_year, 2026)

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_fetch(self):
        with (
            patch.object(Session, "get", side_effect=self.taxcard_testdata),
            EskatClient.from_settings() as eskat_client,
        ):
            data = eskat_client.fetch(
                "0000000001", year=2026, type=DocumentType.TAX_CARD
            )
            self.assertIsInstance(data, EskatTaxCard)

    @override_settings(ESKAT_LOAD_DUMMY=True)
    def test_fetch_2(self):
        with (EskatClient.from_settings() as eskat_client,):
            data = eskat_client.fetch(
                "0000000001", year=2026, type=DocumentType.TAX_CARD
            )
            self.assertIsInstance(data, EskatTaxCard)

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_fetch_http_error(self):
        request_mock = MagicMock()
        request_mock.url = settings.ESKAT_BASE_URL + "/api/taxcard/get/0000000001/2026"
        response_mock = make_response(401, "You shall not pass")
        with (
            patch.object(
                Session,
                "get",
                side_effect=HTTPError(request=request_mock, response=response_mock),
            ),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(FetchFailedException) as ctx,
        ):
            eskat_client.fetch("0000000001", year=2026, type=DocumentType.TAX_CARD)
        self.assertEqual(
            str(ctx.exception),
            "Got HTTP error 401 when trying to fetch from eSkat.\n"
            "URL: https://eskattest/eTaxCommonDataApi/api/taxcard/get/0000000001/2026",
        )

        response_mock = make_response(500, "Someone messed up")
        with (
            patch.object(
                Session,
                "get",
                side_effect=HTTPError(request=request_mock, response=response_mock),
            ),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(FetchFailedException) as ctx,
        ):
            eskat_client.fetch("0000000001", year=2026, type=DocumentType.TAX_CARD)
        self.assertEqual(
            str(ctx.exception),
            "Got HTTP error 500 when trying to fetch from eSkat.\n"
            "URL: https://eskattest/eTaxCommonDataApi/api/taxcard"
            "/get/0000000001/2026",
        )

        response_mock = make_response(404, "Not found")
        with (
            patch.object(
                Session,
                "get",
                side_effect=HTTPError(request=request_mock, response=response_mock),
            ),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(NotFoundException) as ctx,
        ):
            eskat_client.fetch("0000000001", year=2026, type=DocumentType.TAX_CARD)
        self.assertEqual(
            str(ctx.exception),
            "Recipient id 0000000001 (tax_year=2026) was not found at eSkat",
        )

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_get_multiple(self):
        taxcard_data = self.filter_data(self.taxcard_data, 2026, "0000000001")[0]
        response = make_response(
            200,
            {
                "data": [taxcard_data, taxcard_data],
                "message": "string",
                "chunk": 1,
                "chunkSize": 2,
                "totalChunks": 1,
                "totalRecordsInChunks": 2,
            },
        )
        with (
            patch.object(Session, "get", return_value=response),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(EskatMultipleObjectsReturned) as ctx,
        ):
            eskat_client.get_taxcard(cpr="0000000001", year=2026)
        self.assertEqual(
            str(ctx.exception),
            "Multiple TaxCards returned from eSkat for this "
            "recipient and taxyear, needs one unambiguous.",
        )

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_get_none(self):
        response = make_response(
            200,
            {
                "data": [],
                "message": "string",
                "chunk": 1,
                "chunkSize": 2,
                "totalChunks": 1,
                "totalRecordsInChunks": 2,
            },
        )
        with (
            patch.object(Session, "get", return_value=response),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(NotFoundException) as ctx,
        ):
            eskat_client.get_taxcard(cpr="0000000001", year=2026)
        self.assertEqual(
            ctx.exception.message,
            "Recipient id 0000000001 was not found at eSkat",
        )

    def test_address_lines(self):
        taxcard = self.get_taxreport("0000000001", 2026)
        self.assertEqual(taxcard.address_lines, "Testvej 1")
        taxcard.full_address = ""
        self.assertIsNone(taxcard.address_lines)


@override_settings(
    ESKAT_LOAD_DUMMY=False,
    ESKAT_BASE_URL="https://eskattest/eTaxCommonDataApi",
    ESKAT_USERNAME="testuser",
    ESKAT_PASSWORD="testpass",
    ESKAT_VERIFY=False,
    FIXTURES_FOLDER=TestCase.resources_dir,
)
class AdvanceTaxRegistrationTest(EskatTestMixin, BaseTestCase):

    def advance_tax_testdata(self, url):
        match = re.match(
            r"https://eskattest/eTaxCommonDataApi/api/taxadvance/get"
            r"/(?P<type>\d+)"
            r"(?:/(?P<year>\d+))?"
            r"(?:\?(?P<params>.*))?",
            url,
        )
        if match:
            t = match.group("type")
            year = cast_int(match.group("year"))
            items = self.filter_data(self.advance_tax_data, year, t)
            total_items = len(items)

            return make_response(
                200,
                {
                    "data": items,
                    "message": "string",
                    "chunk": 1,
                    "chunkSize": 1,
                    "totalChunks": 1,
                    "totalRecordsInChunks": total_items,
                },
            )

        match = re.match(
            r"https://eskattest/eTaxCommonDataApi/api/taxadvancecvr/getbycpr"
            r"/(?P<type>\d+)",
            url,
        )
        if match:
            t = match.group("type")
            items = self.filter_data(self.advance_tax_cvr_data, None, t)
            total_items = len(items)

            return make_response(
                200,
                {
                    "data": items,
                    "message": "string",
                    "chunk": 1,
                    "chunkSize": 1,
                    "totalChunks": 1,
                    "totalRecordsInChunks": total_items,
                },
            )
        raise ValueError(f"Incorrect id {type}")

    def get_tax_advance(self, year=2024, cpr=None) -> EskatAdvanceTaxRegistration:
        return self.eskat_client.get_advance_tax_registration(year, cpr)

    def test_get_annual_income_by_cpr_year(self):
        with patch.object(Session, "get", side_effect=self.advance_tax_testdata):
            data = self.get_tax_advance(2026, cpr="0000000001")
            self.assertEqual(data.cpr, "0000000001")
            self.assertEqual(data.tax_year, 2026)

            data = self.get_tax_advance(2026, cpr="0000000002")
            self.assertEqual(data.cpr, "0000000002")
            self.assertEqual(data.tax_year, 2026)

    @override_settings(ESKAT_LOAD_DUMMY=True)
    def test_get_none_dummy(self):
        with (
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(NotFoundException) as ctx,
        ):
            eskat_client.get_advance_tax_registration(cpr="0000000003", year=2026)
        self.assertEqual(
            ctx.exception.message,
            "Recipient id 0000000003 was not found at eSkat",
        )

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_fetch(self):
        with (
            patch.object(Session, "get", side_effect=self.advance_tax_testdata),
            EskatClient.from_settings() as eskat_client,
        ):
            data = eskat_client.fetch(
                "0000000001", year=2026, type=DocumentType.ADVANCE_TAX_REGISTRATION
            )
            self.assertIsInstance(data, EskatAdvanceTaxRegistration)

    @override_settings(ESKAT_LOAD_DUMMY=True)
    def test_fetch_2(self):
        with (EskatClient.from_settings() as eskat_client,):
            data = eskat_client.fetch(
                "0000000001", year=2026, type=DocumentType.ADVANCE_TAX_REGISTRATION
            )
            self.assertIsInstance(data, EskatAdvanceTaxRegistration)

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_fetch_http_error(self):
        request_mock = MagicMock()
        request_mock.url = (
            settings.ESKAT_BASE_URL + "/api/taxadvance/get/0000000001/2026"
        )
        response_mock = make_response(401, "You shall not pass")
        with (
            patch.object(
                Session,
                "get",
                side_effect=HTTPError(request=request_mock, response=response_mock),
            ),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(FetchFailedException) as ctx,
        ):
            eskat_client.fetch(
                "0000000001", year=2026, type=DocumentType.ADVANCE_TAX_REGISTRATION
            )
        self.assertEqual(
            str(ctx.exception),
            "Got HTTP error 401 when trying to fetch from eSkat.\n"
            "URL: https://eskattest/eTaxCommonDataApi/api/taxadvance"
            "/get/0000000001/2026",
        )

        response_mock = make_response(500, "Someone messed up")
        with (
            patch.object(
                Session,
                "get",
                side_effect=HTTPError(request=request_mock, response=response_mock),
            ),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(FetchFailedException) as ctx,
        ):
            eskat_client.fetch(
                "0000000001", year=2026, type=DocumentType.ADVANCE_TAX_REGISTRATION
            )
        self.assertEqual(
            str(ctx.exception),
            "Got HTTP error 500 when trying to fetch from eSkat.\n"
            "URL: https://eskattest/eTaxCommonDataApi/api/taxadvance"
            "/get/0000000001/2026",
        )

        response_mock = make_response(404, "Not found")
        with (
            patch.object(
                Session,
                "get",
                side_effect=HTTPError(request=request_mock, response=response_mock),
            ),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(NotFoundException) as ctx,
        ):
            eskat_client.fetch(
                "0000000001", year=2026, type=DocumentType.ADVANCE_TAX_REGISTRATION
            )
        self.assertEqual(
            str(ctx.exception),
            "Recipient id 0000000001 (tax_year=2026) was not found at eSkat",
        )

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_get_multiple(self):
        advance_tax_data = self.filter_data(self.advance_tax_data, 2026, "0000000001")[
            0
        ]
        response = make_response(
            200,
            {
                "data": [advance_tax_data, advance_tax_data],
                "message": "string",
                "chunk": 1,
                "chunkSize": 2,
                "totalChunks": 1,
                "totalRecordsInChunks": 2,
            },
        )
        with (
            patch.object(Session, "get", return_value=response),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(EskatMultipleObjectsReturned) as ctx,
        ):
            eskat_client.get_advance_tax_registration(cpr="0000000001", year=2026)
        self.assertEqual(
            str(ctx.exception),
            "Multiple AdvanceTaxRegistrations returned from eSkat for this "
            "recipient and taxyear, needs one unambiguous.",
        )

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_get_none(self):
        response = make_response(
            200,
            {
                "data": [],
                "message": "string",
                "chunk": 1,
                "chunkSize": 2,
                "totalChunks": 1,
                "totalRecordsInChunks": 2,
            },
        )
        with (
            patch.object(Session, "get", return_value=response),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(NotFoundException) as ctx,
        ):
            eskat_client.get_advance_tax_registration(cpr="0000000001", year=2026)
        self.assertEqual(
            ctx.exception.message,
            "Recipient id 0000000001 was not found at eSkat",
        )

    def test_turnover(self):
        advance_tax_registration = self.get_advance_tax_registration("0000000001", 2026)
        self.assertEqual(advance_tax_registration.turnover, Decimal("20000.00"))

        advance_tax_registration.catchsale_market_income = None
        self.assertEqual(advance_tax_registration.turnover, Decimal("10000.00"))

        advance_tax_registration.catchsale_market_income = Decimal("10000.00")
        advance_tax_registration.business_turnover = None
        self.assertEqual(advance_tax_registration.turnover, Decimal("10000.00"))

        advance_tax_registration.catchsale_market_income = None
        self.assertEqual(advance_tax_registration.turnover, None)

    def test_get_relations(self):
        with patch.object(Session, "get", side_effect=self.advance_tax_testdata):
            data = self.get_advance_tax_registration(cpr="0000000001", tax_year=2026)
            self.assertEqual(len(data.cvr_relations), 2)
            self.assertEqual(data.cvr_relations[0].cpr, "0000000001")
            self.assertEqual(data.cvr_relations[0].cvr, "12345678")
            self.assertEqual(data.cvr_relations[0].cvr_name, "TestVirksomhed1")
            self.assertEqual(data.cvr_relations[1].cpr, "0000000001")
            self.assertEqual(data.cvr_relations[1].cvr, "12345679")
            self.assertEqual(data.cvr_relations[1].cvr_name, "TestVirksomhed2")

            data = self.get_advance_tax_registration(cpr="0000000002", tax_year=2026)
            self.assertEqual(len(data.cvr_relations), 0)

    @override_settings(ESKAT_LOAD_DUMMY=True)
    def test_company_list(self):
        with (patch.object(Session, "get", side_effect=self.advance_tax_testdata),):
            advance_tax_registration = self.get_advance_tax_registration(
                "0000000001", 2026
            )
            self.assertEqual(
                advance_tax_registration.company_list,
                "12345678 TestVirksomhed1, 12345679 TestVirksomhed2",
            )
            data = advance_tax_registration.to_dict()
            self.assertEqual(
                data["company_list"],
                "12345678 TestVirksomhed1, 12345679 TestVirksomhed2",
            )

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_get_relations_http_error(self):
        request_mock = MagicMock()
        request_mock.url = (
            settings.ESKAT_BASE_URL + "/api/taxadvancecvr/get/0000000001/2026"
        )
        with (
            patch.object(
                Session,
                "get",
                side_effect=[
                    make_response(
                        200,
                        {
                            "data": self.filter_data(
                                self.advance_tax_data, 2026, "0000000001"
                            ),
                            "message": "string",
                            "chunk": 1,
                            "chunkSize": 1,
                            "totalChunks": 1,
                            "totalRecordsInChunks": 1,
                        },
                    ),
                    make_response(
                        401,
                        "No access",
                        "https://eskattest/eTaxCommonDataApi/api/taxadvancecvr"
                        "/get/0000000001/2026",
                    ),
                ],
            ),
            EskatClient.from_settings() as eskat_client,
            self.assertRaises(FetchFailedException) as ctx,
        ):
            eskat_client.fetch(
                "0000000001", year=2026, type=DocumentType.ADVANCE_TAX_REGISTRATION
            )
        self.assertEqual(
            str(ctx.exception),
            "Got HTTP error 401 when trying to fetch from eSkat.\n"
            "URL: https://eskattest/eTaxCommonDataApi/api/taxadvancecvr"
            "/get/0000000001/2026",
        )
