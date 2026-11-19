# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

from django.apps import AppConfig
from django.db.models import fields


class ForsendelsesportalConfig(AppConfig):
    name = "forsendelsesportal"

    def ready(self):
        fields.BLANK_CHOICE_LABEL = "-------"
