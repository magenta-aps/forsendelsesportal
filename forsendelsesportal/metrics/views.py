# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

import logging
import tempfile

from django.conf import settings
from django.db import connection
from django.http import HttpResponse
from requests import RequestException

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eboks import EboksClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.exceptions import MessageException

logger = logging.getLogger(__name__)


def health_check_storage(request) -> HttpResponse:
    try:
        with tempfile.NamedTemporaryFile(
            dir=settings.MEDIA_ROOT, delete=True
        ) as temp_file:
            test_content = b"Test"
            temp_file.write(test_content)
            temp_file.flush()
            temp_file.seek(0)

            content = temp_file.read()
            if content != test_content:
                raise ValueError(
                    (
                        "File content does not match, when trying to write and "
                        f"read from file. Expected {test_content.decode('utf-8')}, "
                        f"got {content.decode('utf-8')}"
                    )
                )

        return HttpResponse("OK")
    except Exception:
        logger.exception("Storage health check failed")
        return HttpResponse("ERROR", status=500)


def health_check_database(request) -> HttpResponse:
    try:
        connection.ensure_connection()
        return HttpResponse("OK")
    except Exception:
        logger.exception("Database health check failed")
        return HttpResponse("ERROR", status=500)


def health_check_eskat(request) -> HttpResponse:
    try:
        client = EskatClient.from_settings()
        client.get_tax_scopes()
        return HttpResponse("OK")
    except (RequestException, MessageException):
        logger.exception("Eskat health check failed")
        return HttpResponse("ERROR", status=500)


def health_check_dafo(request) -> HttpResponse:
    try:
        client = DafoClient.from_settings()
        client.get_company(settings.PITU["healthcheck_cvr"])  # type: ignore[misc]
        return HttpResponse("OK")
    except (RequestException, MessageException):
        logger.exception("Datafordeler health check failed")
        return HttpResponse("ERROR", status=500)


def health_check_eboks(request) -> HttpResponse:
    try:
        client = EboksClient.from_settings()
        client.get_client_info()
        return HttpResponse("OK")
    except RequestException:
        logger.exception("Eboks health check failed")
        return HttpResponse("ERROR", status=500)
