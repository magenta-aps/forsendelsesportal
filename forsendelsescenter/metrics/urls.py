# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import List

from django.urls import URLPattern, URLResolver, path
from metrics.views import health_check_database, health_check_storage

urlpatterns: List[URLResolver | URLPattern] = [
    path("health/storage", health_check_storage, name="health_check_storage"),
    path("health/database", health_check_database, name="health_check_database"),
]
