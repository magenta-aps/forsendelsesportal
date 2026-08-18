# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from django.core.management.base import BaseCommand

from forsendelsesportal.clients.eboks import EboksClient
from forsendelsesportal.models import EboksMessage


class Command(BaseCommand):
    filename = __file__

    def handle(self, *args, **kwargs):
        with EboksClient.from_settings() as client:
            EboksMessage.update_final_statuses(client)
