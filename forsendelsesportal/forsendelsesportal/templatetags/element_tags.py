# SPDX-FileCopyrightText: 2024 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from django.template.defaultfilters import register


@register.inclusion_tag(
    "forsendelsesportal/templatetags/language_picker.html", takes_context=True
)
def language_picker(context):
    return {"request": context["request"]}  # pragma: no cover


@register.inclusion_tag(
    "forsendelsesportal/templatetags/error_modal.html", takes_context=True
)
def error_modal(context):
    return {"request": context["request"]}  # pragma: no cover
