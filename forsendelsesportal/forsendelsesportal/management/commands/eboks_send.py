# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from django.core.management.base import BaseCommand

from forsendelsesportal.clients.eboks import EboksClient
from forsendelsesportal.models import Document, DocumentStatus


class Command(BaseCommand):

    def handle(self, *args, **kwargs):
        with EboksClient.from_settings() as client:
            for document in Document.objects.filter(status=DocumentStatus.QUEUED):
                try:
                    document.send(client)
                except Exception as e:
                    self.stdout.write(f"Failed sending to eBoks: {e}")
