# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from typing import Iterable, Tuple, Type

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand
from login.models import User

from forsendelsesportal.models import Document, DocumentBatch, EboksMessage, Template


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
                    print(f"Permissions for model {content_type} are:")
                    for permission in Permission.objects.filter(
                        content_type=content_type,
                    ):
                        print(f"    {permission.codename}")

    def set_group_permissions(self, group: Group, *permissions: Permission):
        for permission in permissions:
            group.permissions.add(permission)

    def handle(self, *args, **options):
        self.setup_reader()
        self.setup_caseworker()
        self.setup_editor()
        self.setup_approver()
        self.setup_mass_sender()
        self.setup_administrator()

    def setup_reader(self):
        readonly_group, _ = Group.objects.get_or_create(name="reader")
        self.set_group_permissions(
            readonly_group,
            *self.get_permissions(
                (DocumentBatch, ("view", "list")),
                (Document, ("view", "list")),
            ),
        )

    def setup_caseworker(self):
        caseworker_group, _ = Group.objects.get_or_create(name="caseworker")
        self.set_group_permissions(
            caseworker_group,
            *self.get_permissions(
                (
                    DocumentBatch,
                    ("view", "create_from_link", "change"),
                ),
                (
                    Document,
                    (
                        "view",
                        "add",
                        "send",
                    ),
                ),
            ),
        )

    def setup_approver(self):
        readonly_group, _ = Group.objects.get_or_create(name="approver")
        self.set_group_permissions(
            readonly_group,
            *self.get_permissions(
                (DocumentBatch, ("approve", "list", "view", "change")),
                (Document, ("view", "list")),
            ),
        )

    def setup_editor(self):
        editor_group, _ = Group.objects.get_or_create(name="editor")
        self.set_group_permissions(
            editor_group,
            *self.get_permissions(
                (Template, ("list", "view", "add", "change", "delete")),
                (Document, ("list", "view")),
            ),
        )

    def setup_mass_sender(self):
        sender_group, _ = Group.objects.get_or_create(name="mass_sender")
        self.set_group_permissions(
            sender_group,
            *self.get_permissions(
                (DocumentBatch, ("list", "view", "add", "submit", "send", "change")),
                (
                    Document,
                    (
                        "list",
                        "view",
                    ),
                ),
            ),
        )

    def setup_administrator(self):
        admin_group, _ = Group.objects.get_or_create(name="administrator")
        self.set_group_permissions(
            admin_group,
            *self.get_permissions(
                (
                    DocumentBatch,
                    (
                        "add",
                        "view",
                        "list",
                        "create_from_link",
                    ),
                ),
                (
                    Document,
                    (
                        "view",
                        "list",
                        "add",
                        "send",
                    ),
                ),
                (
                    User,
                    (
                        "view",
                        "add",
                        "change",
                        "delete",
                    ),
                ),
                (
                    EboksMessage,
                    (
                        "view",
                        "list",
                    ),
                ),
            ),
        )
