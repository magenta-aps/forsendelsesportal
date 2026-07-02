from django.test import TestCase as TestCaseBase
from django.test import override_settings

TEST_STORAGE = "/tmp/storage-test"


@override_settings(MEDIA_ROOT=TEST_STORAGE)
class TestCase(TestCaseBase):
    pass
