# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import List

from django.conf import settings
from django.contrib import admin
from django.urls import URLPattern, URLResolver, include, path
from django.views.i18n import JavaScriptCatalog
from metrics.urls import urlpatterns as metrics_urls
from project.api import api
from two_factor.urls import urlpatterns as two_factor_urls

urlpatterns: List[URLResolver | URLPattern] = [
    path("i18n/", include("django.conf.urls.i18n")),
    path("jsi18n/", JavaScriptCatalog.as_view(), name="javascript-catalog"),
    path("admin/", admin.site.urls),
    path(
        "",
        include(
            "forsendelsesportal.urls",
            namespace="forsendelsesportal",
        ),
    ),
    path(
        "",
        include(
            "login.urls",
            namespace="login",
        ),
    ),
    path("api/", api.urls),
    path("", include(two_factor_urls)),
    path("metrics/", include(metrics_urls)),
]

if not settings.TESTING:  # type: ignore[misc]
    from debug_toolbar.toolbar import debug_toolbar_urls

    urlpatterns = [
        *urlpatterns,
    ] + debug_toolbar_urls()
