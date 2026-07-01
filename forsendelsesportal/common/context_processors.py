# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

from django.conf import settings


def nav_context(request):
    return {"version": settings.VERSION, "contact_email": settings.CONTACT_EMAIL}
