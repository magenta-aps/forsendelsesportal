# SPDX-FileCopyrightText: 2025 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from collections import defaultdict
from uuid import uuid4

from django.core.management.base import BaseCommand
from django.utils import timezone

from forsendelsesportal.clients.dafo import DafoClient
from forsendelsesportal.clients.eskat import EskatClient
from forsendelsesportal.data import DafoPerson, EskatReportF1, EskatReportF4
from forsendelsesportal.models import (
    DocumentBatch,
    DocumentStatus,
    DocumentType,
    EboksMessage,
    Template,
)


class Command(BaseCommand):
    def handle(self, *args, **options):
        eskat_dummydata = defaultdict(dict)
        dafo_dummydata = defaultdict(dict)

        for response in EskatClient.load_dummy_data():
            eskat_dummydata[response.__class__.__name__][response.cpr] = response

        for response in DafoClient.load_dummy_data():
            dafo_dummydata[response.__class__.__name__][response.id] = response

        template: Template = Template.objects.get(type=DocumentType.TAX_CARD)
        batch1: DocumentBatch = DocumentBatch.objects.create(template=template)

        batch1.create_documents(
            contexts={
                "0000000001": {
                    **eskat_dummydata[EskatReportF1.__name__]["0000000001"].to_dict(),
                    **eskat_dummydata[EskatReportF4.__name__]["0000000001"].to_dict(),
                    **dafo_dummydata[DafoPerson.__name__]["0000000001"].to_dict(),
                },
                "0000000002": {
                    **eskat_dummydata[EskatReportF1.__name__]["0000000002"].to_dict(),
                    **eskat_dummydata[EskatReportF4.__name__]["0000000001"].to_dict(),
                    **dafo_dummydata[DafoPerson.__name__]["0000000002"].to_dict(),
                },
            },
            tax_year=2026,
        )
        document1_1 = batch1.document_set.all()[0]
        EboksMessage.objects.create(
            document=document1_1,
            status=DocumentStatus.FAILED,
            message_id=str(uuid4()),
            sent_time=timezone.now(),
        )
        EboksMessage.objects.create(
            document=document1_1,
            status=DocumentStatus.SENT,
            message_id=str(uuid4()),
            sent_time=timezone.now(),
        )
        document1_1.sent_time = timezone.now()
        document1_1.status = DocumentStatus.SENT
        document1_1.save(
            update_fields=(
                "status",
                "sent_time",
            )
        )

        document1_2 = batch1.document_set.all()[1]
        EboksMessage.objects.create(
            document=document1_2,
            status=DocumentStatus.SENT,
            message_id=str(uuid4()),
            sent_time=timezone.now(),
        )
        document1_2.sent_time = timezone.now()
        document1_2.status = DocumentStatus.SENT
        document1_2.save(
            update_fields=(
                "status",
                "sent_time",
            )
        )

        batch2: DocumentBatch = DocumentBatch.objects.create(template=template)
        batch2.create_documents(
            contexts={
                "0000000001": {
                    **eskat_dummydata[EskatReportF1.__name__]["0000000001"].to_dict(),
                    **eskat_dummydata[EskatReportF4.__name__]["0000000001"].to_dict(),
                    **dafo_dummydata[DafoPerson.__name__]["0000000001"].to_dict(),
                },
                "0000000002": {
                    **eskat_dummydata[EskatReportF1.__name__]["0000000002"].to_dict(),
                    **eskat_dummydata[EskatReportF4.__name__]["0000000001"].to_dict(),
                    **dafo_dummydata[DafoPerson.__name__]["0000000001"].to_dict(),
                },
            },
            tax_year=2027,
        )
