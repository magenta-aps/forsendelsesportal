from django.core.management import call_command
from django.test import TestCase


class DummyDataTest(TestCase):
    def test_create_dummy_data(self):
        call_command("create_dummy_data")
        # TODO: check created data
