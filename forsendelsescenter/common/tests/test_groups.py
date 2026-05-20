from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.test import TestCase
from login.management.commands.create_groups import Command
from login.models import User


class GroupDataTest(TestCase):
    def test_create_groups(self):
        call_command("create_groups")
        # TODO: check created data


class CreateGroupsHelpersTest(TestCase):
    def test_get_permissions_yields_expected_permissions(self):
        command = Command()
        permissions = list(command.get_permissions((User, ["add", "view"])))
        codenames = {p.codename for p in permissions}
        self.assertEqual(codenames, {"add_user", "view_user"})
        self.assertTrue(all(isinstance(p, Permission) for p in permissions))

    def test_set_group_permissions_adds_permissions(self):
        command = Command()
        group = Group.objects.create(name="test-group")
        permissions = list(command.get_permissions((User, ["add", "change"])))
        command.set_group_permissions(group, *permissions)
        self.assertEqual(
            {p.codename for p in group.permissions.all()},
            {"add_user", "change_user"},
        )
