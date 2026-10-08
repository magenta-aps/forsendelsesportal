# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.test import TestCase, override_settings
from requests import HTTPError, Response
from requests.exceptions import ConnectTimeout, ReadTimeout, SSLError, TooManyRedirects

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eboks import EboksClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.tests.test_eboks import EboksTestMixin


class MetricsTest(TestCase):
    def test_health_check_storage(self):
        resp = self.client.get("/metrics/health/storage")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b"OK")

    def test_health_check_storage_value_error(
        self,
    ):
        with patch("tempfile.NamedTemporaryFile") as mock_tempfile:
            mock_tempfile.read = MagicMock(return_value=b"invalid_content")
            resp = self.client.get("/metrics/health/storage")
            self.assertEqual(resp.status_code, 500)
            self.assertEqual(resp.content, b"ERROR")

    def test_health_check_database(self):
        resp = self.client.get("/metrics/health/database")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b"OK")

    def test_health_check_database_exception(self):
        with patch(
            "django.db.connection.ensure_connection",
            side_effect=Exception("Database connection failed"),
        ):
            resp = self.client.get("/metrics/health/database")
            self.assertEqual(resp.status_code, 500)
            self.assertEqual(resp.content, b"ERROR")

    @override_settings(ESKAT_BASE_URL="http://djangotest")
    def test_health_check_eskat(self):
        with patch.object(EskatClient, "get", return_value={"data": {"foo": "bar"}}):
            resp = self.client.get("/metrics/health/eskat")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.content, b"OK")

    @override_settings(ESKAT_BASE_URL="http://djangotest")
    def test_health_check_eskat_exception(self):
        with patch.object(EskatClient, "get") as mock_get:
            for exception_class in (
                HTTPError,
                SSLError,
                ConnectTimeout,
                ReadTimeout,
                TooManyRedirects,
            ):
                mock_get.side_effect = exception_class("Uh-oh!")
                resp = self.client.get("/metrics/health/eskat")
                self.assertEqual(resp.status_code, 500)
                self.assertEqual(resp.content, b"ERROR")

    def test_health_check_dafo(self):
        with (
            patch.object(
                DafoClient,
                "get",
                return_value={
                    "cvrNummer": "12345678",
                    "navn": "Test",
                    "adresse": "Testvej 1",
                    "postnummer": 1234,
                },
            ),
            override_settings(
                PITU={
                    **settings.PITU,
                    "healthcheck_cvr": "12345678",
                    "load_dummy": False,
                }
            ),
        ):
            resp = self.client.get("/metrics/health/dafo")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.content, b"OK")

    def test_health_check_dafo_exception(self):
        with (
            patch.object(DafoClient, "get") as mock_get,
            override_settings(
                PITU={
                    **settings.PITU,
                    "healthcheck_cvr": "12345678",
                    "load_dummy": False,
                }
            ),
        ):
            request_mock = MagicMock()
            request_mock.url = "http://foobar"
            response_mock = MagicMock()
            response_mock.status_code = 403
            for exception in (
                HTTPError(request=request_mock, response=response_mock),
                SSLError("Uh-oh!"),
                ConnectTimeout("Uh-oh!"),
                ReadTimeout("Uh-oh!"),
                TooManyRedirects("Uh-oh!"),
            ):
                mock_get.side_effect = exception
                resp = self.client.get("/metrics/health/dafo")
                self.assertEqual(resp.status_code, 500)
                self.assertEqual(resp.content, b"ERROR")

    @override_settings(EBOKS=EboksTestMixin.test_settings())
    def test_health_check_eboks(self):
        response = Response()
        response._content = b'{"foo": "bar"}'
        with patch.object(EboksClient, "request", return_value=response):
            resp = self.client.get("/metrics/health/eboks")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.content, b"OK")

    @override_settings(EBOKS=EboksTestMixin.test_settings())
    def test_health_check_eboks_exception(self):
        with patch.object(EboksClient, "request") as mock_get:
            for exception_class in (
                HTTPError,
                SSLError,
                ConnectTimeout,
                ReadTimeout,
                TooManyRedirects,
            ):
                mock_get.side_effect = exception_class("Uh-oh!")
                resp = self.client.get("/metrics/health/eboks")
                self.assertEqual(resp.status_code, 500)
                self.assertEqual(resp.content, b"ERROR")
