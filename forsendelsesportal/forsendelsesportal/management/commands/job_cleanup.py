# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone
from django_rq import get_connection

from forsendelsesportal.models import (
    FillBatchJob,
    ForsJob,
)


class Command(BaseCommand):
    def handle(self, *args, **options):
        cutoff_time = timezone.now() - timedelta(seconds=settings.REDIS_CLEANUP_SECONDS)
        connection = get_connection(list(settings.RQ_QUEUES.keys())[0])
        for job_class in (FillBatchJob,):
            job: ForsJob
            for job in job_class.objects.filter(updated__lt=cutoff_time):
                job.clear_redis(connection)
