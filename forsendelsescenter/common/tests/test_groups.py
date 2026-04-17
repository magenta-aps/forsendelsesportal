from django.core.management import call_command
from django.test import TestCase


class GroupDataTest(TestCase):
    def test_create_groups(self):
        call_command("create_groups")
        # TODO: check created data
