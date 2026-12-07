# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from datetime import timedelta
from pathlib import Path

from django.core.management.base import BaseCommand
from django.utils import timezone

from forsendelsesportal.models import (
    DocumentBatch,
)


class Command(BaseCommand):

    def add_arguments(self, parser):
        parser.add_argument("retention_days", type=int)

    def handle(self, *args, **options):
        retention_days = options["retention_days"]
        if retention_days <= 0:
            raise ValueError("retention_days must be greater than 0")
        cutoff_time = timezone.now() - timedelta(days=7)
        tempdir = Path("/tmp")
        for subdir in tempdir.iterdir():
            if subdir.name.startswith("batch_"):
                try:
                    batch_pk: int = int(subdir.name[6:])
                except ValueError:
                    continue
                clean = False
                try:
                    batch: DocumentBatch = DocumentBatch.objects.get(pk=batch_pk)
                    if batch.first_created < cutoff_time:
                        clean = True
                except DocumentBatch.DoesNotExist:
                    clean = True
                if clean:
                    for file in subdir.iterdir():
                        file.unlink()
                    subdir.rmdir()
