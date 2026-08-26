# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

User = get_user_model()


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("username", type=str)
        parser.add_argument("firstname", type=str)
        parser.add_argument("lastname", type=str)
        parser.add_argument("-p", "--password", type=str)
        parser.add_argument("-s", "--is_staff", action="store_true")
        parser.add_argument("-S", "--is_superuser", action="store_true")
        parser.add_argument("-g", "--groups", type=str, nargs="+")
        parser.add_argument("-a", "--api-key", type=str)
        parser.add_argument("-e", "--email", type=str)
        parser.add_argument("--no-totp", action="store_true")
        # TODO: more arguments?

    def handle(self, *args, **options):
        api_key = options["api_key"] or None
        api_key_hash = make_password(api_key) if api_key not in (None, "") else None

        user, _ = User.objects.update_or_create(
            username=options["username"],
            defaults={
                "is_staff": options["is_staff"],
                "is_superuser": options["is_superuser"],
                "first_name": options["firstname"],
                "last_name": options["lastname"],
                "email": options["email"],
                "api_key_hash": api_key_hash,
                "needs_totp": not options["no_totp"],
            },
        )
        password = options["password"]
        if password:
            if not user.check_password(password):
                user.set_password(password)
            else:
                user.set_unusable_password()

        user.save()

        groups = options.get("groups")
        if groups:
            for group_name in groups:
                try:
                    group = Group.objects.get(name=group_name)
                    user.groups.add(group)
                except Group.DoesNotExist:
                    self.stdout.write(f"Group {group_name} does not exist")
