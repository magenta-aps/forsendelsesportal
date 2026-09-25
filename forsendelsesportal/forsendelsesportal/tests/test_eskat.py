# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

import json
import re
from io import TextIOBase
from math import ceil
from threading import current_thread
from typing import Any, List
from unittest.mock import patch
from urllib.parse import parse_qs

from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from requests import HTTPError, Response, Session

from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.data import EskatTaxCard
from forsendelsesportal.tests.base import EskatTestMixin, TestCase


def make_response(status_code: int, content: str | dict):
    if isinstance(content, dict):
        content = json.dumps(content)
    response = Response()
    response.status_code = status_code
    response._content = content.encode("utf-8")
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

    def test_get_401(self):
        client = EskatClient.from_settings()
        with patch.object(
            Session,
            "get",
            return_value=make_response(401, "You shall not pass"),
        ):
            with self.assertRaises(HTTPError) as error:
                client.get("/api/test")
                self.assertEqual(error.exception.response.status_code, 401)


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
class TestTaxCard(EskatTestMixin, BaseTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.eskat_client = EskatClient.from_settings()

    def taxcard_testdata(self, url):
        match = re.match(
            r"https://eskattest/eTaxCommonDataApi/api/taxcard/get"
            r"/(?P<type>chunks/all|all|\d+)"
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

        # Eskat sometimes does this, and we need to check the code that compensates
        if len(items) == 1:
            items = items[0]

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

    def get_tax_card(self, year=2024, cpr=None, chunk_size=20) -> list[EskatTaxCard]:
        return list(self.eskat_client.get_taxcard(year, cpr, chunk_size))

    def test_get_annual_income_by_year(self):
        with patch.object(Session, "get", side_effect=self.taxcard_testdata):
            data = self.get_tax_card(2026)
            self.assertEqual(len(data), 2)
            data.sort(key=lambda item: item.cpr)

            self.assertEqual(data[0].cpr, "0000000001")
            self.assertEqual(data[0].tax_year, 2026)
            self.assertEqual(data[1].cpr, "0000000002")
            self.assertEqual(data[1].tax_year, 2026)

    def test_get_annual_income_by_year_chunked(self):
        with patch.object(Session, "get", side_effect=self.taxcard_testdata):
            data = self.get_tax_card(2026, chunk_size=1)
            self.assertEqual(len(data), 2)
            data.sort(key=lambda item: item.cpr)
            self.assertEqual(data[0].cpr, "0000000001")
            self.assertEqual(data[0].tax_year, 2026)
            self.assertEqual(data[1].cpr, "0000000002")
            self.assertEqual(data[1].tax_year, 2026)

    def test_get_annual_income_by_cpr_year(self):
        with patch.object(Session, "get", side_effect=self.taxcard_testdata):
            data = self.get_tax_card(2026, cpr="0000000001")
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0].cpr, "0000000001")
            self.assertEqual(data[0].tax_year, 2026)

            data = self.get_tax_card(2026, cpr="0000000002")
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0].cpr, "0000000002")
            self.assertEqual(data[0].tax_year, 2026)

    @override_settings(ESKAT_LOAD_DUMMY=False)
    def test_fetch(self):
        with (
            patch.object(Session, "get", side_effect=self.taxcard_testdata),
            EskatClient.from_settings() as eskat_client,
        ):
            data = list(eskat_client.fetch("0000000001", year=2026))
            self.assertEqual(len(data), 1)
            self.assertIsInstance(data[0], EskatTaxCard)

    @override_settings(ESKAT_LOAD_DUMMY=True)
    def test_fetch_2(self):
        with (
            patch.object(Session, "get", side_effect=self.taxcard_testdata),
            EskatClient.from_settings() as eskat_client,
        ):
            data = list(eskat_client.fetch("0000000001", year=2026))
            self.assertEqual(len(data), 1)
            self.assertIsInstance(data[0], EskatTaxCard)

    def test_address_lines(self):
        taxcard = self.get_taxreport("0000000001", 2026)
        self.assertEqual(taxcard.address_lines, "Testvej 1")
        taxcard.full_address = ""
        self.assertIsNone(taxcard.address_lines)
