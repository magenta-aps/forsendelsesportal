# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import List

from django.urls import URLPattern, URLResolver, path

from forsendelsescenter.views import RootView

app_name = "forsendelsescenter"

urlpatterns: List[URLResolver | URLPattern] = [
    path("", RootView.as_view(), name="root"),
]
