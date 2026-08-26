# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import Iterable, Tuple, Type

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand

from forsendelsesportal.models import Document, DocumentBatch


class Command(BaseCommand):
    help = "Creates groups"

    def get_permissions(self, *modelactions: Tuple[Type, Iterable[str]]):
        for model, actions in modelactions:
            content_type = ContentType.objects.get_for_model(
                model, for_concrete_model=False
            )
            for action in actions:
                codename = f"{action}_{content_type.model}"
                try:
                    yield Permission.objects.get(
                        codename=codename,
                        content_type=content_type,
                    )
                except Permission.DoesNotExist:  # pragma: no cover
                    print(
                        f"Did not find permission with codename {codename} "
                        f"and content_type={content_type}"
                    )

    def set_group_permissions(self, group: Group, *permissions: Permission):
        for permission in permissions:
            group.permissions.add(permission)

    def handle(self, *args, **options):
        self.setup_eskat()

    def setup_eskat(self):
        eskat_group, _ = Group.objects.get_or_create(name="eskat")
        self.set_group_permissions(
            eskat_group,
            *self.get_permissions(
                (
                    DocumentBatch,
                    (
                        "view",
                        "create_from_link",
                    ),
                ),
                (Document, ("view", "send")),
            ),
        )
