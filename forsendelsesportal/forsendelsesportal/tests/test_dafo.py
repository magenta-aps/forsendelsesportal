# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from unittest.mock import MagicMock, call

from django.test.utils import override_settings
from requests import HTTPError

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.data import DafoCompany, DafoPerson
from forsendelsesportal.exceptions import FetchFailedException, NotFoundException
from forsendelsesportal.tests.base import TestCase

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


@override_settings(PITU=pitu_test_settings, FIXTURES_FOLDER=TestCase.resources_dir)
class DafoTest(TestCase):

    def setUp(self):
        super().setUp()
        self.response_mock = MagicMock()
        self.session_mock = MagicMock()
        self.session_mock.get.return_value = self.response_mock
        self.dafo_client = DafoClient.from_settings()
        self.dafo_client.session = self.session_mock
        self.dafo_client._session = self.session_mock
        self.response_mock.json.side_effect = None

    def test_pitu_client(self):
        self.assertEqual(self.dafo_client.cert, ("test_cert", "test_key"))
        self.assertEqual(self.dafo_client.root_ca, "test_ca")
        self.assertEqual(self.dafo_client.base_url, "test_url")
        self.assertEqual(self.dafo_client.timeout, 60)

    def test_close_pitu_client(self):
        self.assertFalse(self.dafo_client.session.close.called)
        self.dafo_client.close()
        self.assertTrue(self.dafo_client.session.close.called)

    def test_get_request(self):
        self.response_mock.json.return_value = {"foo": "bar"}
        json_response = self.dafo_client.get(service="PITU/service", path="/foo/bar")
        self.assertTrue(self.dafo_client.session.get.called)
        self.assertIn(
            call(
                "test_url/foo/bar",
                params={},
                timeout=60,
                headers={"Uxp-Service": "PITU/service"},
            ),
            self.dafo_client.session.get.mock_calls,
        )
        self.assertEqual(json_response["foo"], "bar")

    def test_get_person_info(self):
        self.response_mock.json.return_value = {
            "cprNummer": "0101011234",
            "fornavn": "Tester",
            "efternavn": "Testersen",
            "køn": "M",
            "adresse": "Testvej 42",
            "myndighedskode": 123,
            "kommune": "TEST",
            "postnummer": 1234,
            "bynavn": "Testby",
            "landekode": "XX",
        }
        with self.dafo_client as client:
            person: DafoPerson = client.get_person("0101011234")
        self.assertTrue(self.dafo_client.session.get.called)
        self.assertEqual(
            person,
            DafoPerson(
                cpr="0101011234",
                first_name="Tester",
                last_name="Testersen",
                address="Testvej 42",
                municipality_code=123,
                municipality_name="Test",
                post_code=1234,
                city="Testby",
                country_code="XX",
            ),
        )

    @override_settings(PITU={**pitu_test_settings, "load_dummy": False})
    def test_fetch_person(self):
        self.response_mock.json.return_value = {
            "cprNummer": "0101011234",
            "fornavn": "Tester",
            "efternavn": "Testersen",
            "køn": "M",
            "adresse": "Testvej 42",
            "myndighedskode": 123,
            "kommune": "TEST",
            "postnummer": 1234,
            "bynavn": "Testby",
            "landekode": "XX",
        }
        with self.dafo_client as client:
            person: DafoPerson = client.fetch("0101011234")
        self.assertTrue(self.dafo_client.session.get.called)
        self.assertIsNotNone(person)
        self.assertEqual(
            person,
            DafoPerson(
                cpr="0101011234",
                first_name="Tester",
                last_name="Testersen",
                address="Testvej 42",
                municipality_code=123,
                municipality_name="Test",
                post_code=1234,
                city="Testby",
                country_code="XX",
            ),
        )

    @override_settings(PITU={**pitu_test_settings, "load_dummy": True})
    def test_fetch_dummy_person(self):
        with self.dafo_client as client:
            client.load_dummy = True
            person: DafoPerson = client.fetch("0000000002")
        self.assertIsNotNone(person)
        self.assertEqual(
            person,
            DafoPerson(
                cpr="0000000002",
                first_name="Tast",
                last_name="Tastersen",
                address="Testvej 1",
                post_code=1234,
                city="Testby",
                municipality_code=123,
                municipality_name="Testby",
                country_code="TEST",
            ),
        )

    def test_get_person_info_non_dict(self):
        self.response_mock.json.return_value = "Foobar"
        with self.assertRaises(ValueError) as ctx:
            self.dafo_client.get_person("0101011234")
        self.assertEqual(str(ctx.exception), "Returned value from Dafo is not a dict")

    def test_person_http_404(self):
        self.response_mock.status_code = 404
        self.response_mock.raise_for_status.side_effect = HTTPError(
            response=self.response_mock
        )
        with self.assertRaises(NotFoundException) as ctx:
            self.dafo_client.get_person("0101011234")
        self.assertEqual(
            ctx.exception.message,
            "Recipient id 0101011234 was not found at Datafordeler",
        )

    def test_person_http_500(self):
        self.response_mock.status_code = 500
        self.response_mock.raise_for_status.side_effect = HTTPError(
            response=self.response_mock
        )
        with self.assertRaises(FetchFailedException):
            self.dafo_client.get_person("0101011234")

    def test_get_company_info(self):
        self.response_mock.json.return_value = {
            "cvrNummer": "12345678",
            "navn": "TestFirma",
            "adresse": "Testvej 42",
            "myndighedskode": 123,
            "kommune": "TEST",
            "postnummer": 1234,
            "bynavn": "Testby",
            "landekode": "XX",
        }
        with self.dafo_client as client:
            company: DafoCompany = client.get_company("12345678")
        self.assertTrue(self.dafo_client.session.get.called)
        self.assertEqual(
            company,
            DafoCompany(
                cvr="12345678",
                name="TestFirma",
                address="Testvej 42",
                municipality_code=123,
                municipality_name="Test",
                post_code=1234,
                city="Testby",
                country_code="XX",
            ),
        )

    def test_get_company_info_non_dict(self):
        self.response_mock.json.return_value = "Foobar"
        with self.assertRaises(ValueError) as ctx:
            self.dafo_client.get_company("12345678")
        self.assertEqual(str(ctx.exception), "Returned value from Dafo is not a dict")

    def test_company_http_404(self):
        self.response_mock.status_code = 404
        self.response_mock.raise_for_status.side_effect = HTTPError(
            response=self.response_mock
        )
        with self.assertRaises(NotFoundException) as ctx:
            self.dafo_client.get_company("12345678")
        self.assertEqual(
            ctx.exception.message, "Recipient id 12345678 was not found at Datafordeler"
        )

    def test_company_http_500(self):
        self.response_mock.status_code = 500
        self.response_mock.raise_for_status.side_effect = HTTPError(
            response=self.response_mock
        )
        with self.assertRaises(FetchFailedException):
            self.dafo_client.get_company("12345678")

    @override_settings(PITU={**pitu_test_settings, "load_dummy": False})
    def test_fetch_company(self):
        self.response_mock.json.return_value = {
            "cvrNummer": "12345678",
            "navn": "TestFirma",
            "adresse": "Testvej 42",
            "myndighedskode": 123,
            "kommune": "TEST",
            "postnummer": 1234,
            "bynavn": "Testby",
            "landekode": "XX",
        }
        with self.dafo_client as client:
            company: DafoCompany = client.fetch("12345678")
        self.assertTrue(self.dafo_client.session.get.called)
        self.assertIsNotNone(company)
        self.assertEqual(
            company,
            DafoCompany(
                cvr="12345678",
                name="TestFirma",
                address="Testvej 42",
                municipality_code=123,
                municipality_name="Test",
                post_code=1234,
                city="Testby",
                country_code="XX",
            ),
        )

    @override_settings(PITU={**pitu_test_settings, "load_dummy": True})
    def test_fetch_company_dummy(self):
        with DafoClient.from_settings() as client:
            with self.assertRaises(NotFoundException) as ctx:
                company: DafoCompany = client.fetch("99999999")
            self.assertEqual(
                str(ctx.exception),
                "Recipient id 99999999 was not found at Datafordeler",
            )

            company = client.fetch("10000001")
        self.assertFalse(self.dafo_client.session.get.called)
        self.assertIsNotNone(company)
        self.assertEqual(
            company,
            DafoCompany(
                cvr="10000001",
                name="TestFirma",
                address="Testvej 42",
                municipality_code=123,
                municipality_name="Test",
                post_code=1234,
                city="Testby",
                country_code="XX",
            ),
        )
