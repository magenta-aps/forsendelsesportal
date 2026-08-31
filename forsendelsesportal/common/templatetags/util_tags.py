# SPDX-FileCopyrightText: 2024 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import Type

from django.db.models import TextChoices
from django.template.defaultfilters import register


@register.filter(name="concat")
def concat(item, value):
    return f"{item}{value}"


@register.filter(name="enum_label")
def enum_label(item: Type[TextChoices], value: str):
    return item(value).label
