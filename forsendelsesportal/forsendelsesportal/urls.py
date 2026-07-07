# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import List

from django.urls import URLPattern, URLResolver, path

from forsendelsesportal.views import (
    RootView,
    TemplateDetailView,
    TemplateDownloadView,
    TemplateListView,
)

app_name = "forsendelsesportal"

urlpatterns: List[URLResolver | URLPattern] = [
    path("", RootView.as_view(), name="root"),
    path("template", TemplateListView.as_view(), name="template_list"),
    path("template/<int:pk>", TemplateDetailView.as_view(), name="template_detail"),
    path(
        "template/<int:pk>/download",
        TemplateDownloadView.as_view(),
        name="template_download",
    ),
]
