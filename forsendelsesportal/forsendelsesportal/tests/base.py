import os.path
from shutil import rmtree

from django.test import TestCase as TestCaseBase
from django.test import override_settings

TEST_STORAGE = "/tmp/storage-test"


@override_settings(MEDIA_ROOT=TEST_STORAGE)
class TestCase(TestCaseBase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        if os.path.isdir(TEST_STORAGE):
            rmtree(TEST_STORAGE)
