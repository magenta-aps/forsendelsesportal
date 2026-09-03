# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

from django.template.defaultfilters import register
from login.models import User


@register.filter
def has_permissions(user: User, permissions: str) -> bool:
    permission_names: list[str] = permissions.split(",")
    return all(user.has_perm(perm) for perm in permission_names)
