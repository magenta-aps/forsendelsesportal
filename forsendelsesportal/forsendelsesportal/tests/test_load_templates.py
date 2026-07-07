import os
import time
from shutil import rmtree

from django.conf import settings
from django.core.management import call_command
from django.test import override_settings

from forsendelsesportal.models import DocumentType, Template
from forsendelsesportal.tests.base import TestCase


@override_settings(FIXTURES_FOLDER="/tmp/fixtures")
class LoadTemplateTest(TestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

    def tearDown(self):
        self.clear_files()

    def create_file(self, typ: DocumentType, name: str, data: bytes):
        path = os.path.join("/tmp", "fixtures", "templates", typ.name)
        os.makedirs(path, exist_ok=True)
        file_path = os.path.join(path, name)
        with open(file_path, "wb") as fp:
            fp.write(data)
        return file_path

    def clear_files(self):
        rmtree(os.path.join("/tmp", "fixtures", "templates"), ignore_errors=True)

    def test_create_blank(self):
        self.create_file(DocumentType.FINAL_SETTLEMENT, "tmp1.odt", b"testdata")
        call_command("load_templates", verbosity=0)
        template = Template.objects.order_by("-pk").first()
        self.assertIsNotNone(template)
        self.assertEqual(template.name, "tmp1")
        with template.template_file.open() as fp:
            self.assertEqual(fp.read(), b"testdata")
        self.assertEqual(template.history.count(), 1)
        historic_file_name = os.path.join(
            settings.MEDIA_ROOT, template.history.first().template_file
        )
        with open(historic_file_name, "rb") as fp:
            self.assertEqual(fp.read(), b"testdata")

    def test_update_existing(self):
        self.create_file(DocumentType.FINAL_SETTLEMENT, "tmp1.odt", b"testdata1")
        call_command("load_templates", verbosity=0)
        time.sleep(0.01)
        self.create_file(DocumentType.FINAL_SETTLEMENT, "tmp1.odt", b"testdata2")
        call_command("load_templates", verbosity=0)
        template = Template.objects.order_by("-pk").first()
        self.assertIsNotNone(template)
        self.assertEqual(template.name, "tmp1")
        with template.template_file.open() as fp:
            self.assertEqual(fp.read(), b"testdata2")
        self.assertEqual(template.history.count(), 2)
        historic_file_name = os.path.join(
            settings.MEDIA_ROOT, template.history.all()[1].template_file
        )
        with open(historic_file_name, "rb") as fp:
            self.assertEqual(fp.read(), b"testdata1")

    def test_fail_update_existing_unchanged(self):
        # Contents are the same, so checksum will match and we do not update
        self.create_file(DocumentType.FINAL_SETTLEMENT, "tmp1.odt", b"testdata")
        call_command("load_templates", verbosity=0)
        time.sleep(0.01)
        self.create_file(DocumentType.FINAL_SETTLEMENT, "tmp1.odt", b"testdata")
        call_command("load_templates", verbosity=0)
        template = Template.objects.order_by("-pk").first()
        self.assertIsNotNone(template)
        self.assertEqual(template.name, "tmp1")
        with template.template_file.open() as fp:
            self.assertEqual(fp.read(), b"testdata")
        self.assertEqual(template.history.count(), 1)
        historic_file_name = os.path.join(
            settings.MEDIA_ROOT, template.history.first().template_file
        )
        with open(historic_file_name, "rb") as fp:
            self.assertEqual(fp.read(), b"testdata")

    def test_fail_update_existing_older(self):
        path1 = self.create_file(
            DocumentType.FINAL_SETTLEMENT, "tmp1.odt", b"testdata1"
        )
        call_command("load_templates", verbosity=0)
        time.sleep(0.01)
        path2 = self.create_file(
            DocumentType.FINAL_SETTLEMENT, "tmp1.odt", b"testdata2"
        )
        # Put older timestamp on path2
        mod_time = os.path.getmtime(path1) - 1
        os.utime(path2, (mod_time, mod_time))
        call_command("load_templates")
        template = Template.objects.order_by("-pk").first()
        self.assertIsNotNone(template)
        self.assertEqual(template.name, "tmp1")
        with template.template_file.open() as fp:
            self.assertEqual(fp.read(), b"testdata1")
        self.assertEqual(template.history.count(), 1)
        historic_file_name = os.path.join(
            settings.MEDIA_ROOT, template.history.first().template_file
        )
        with open(historic_file_name, "rb") as fp:
            self.assertEqual(fp.read(), b"testdata1")

    def test_fail_not_odt(self):
        self.create_file(DocumentType.FINAL_SETTLEMENT, "tmp1.docx", b"testdata")
        call_command("load_templates", verbosity=0)
        template = Template.objects.order_by("-pk").first()
        self.assertIsNone(template)

    @override_settings(FIXTURES_FOLDER=None)
    def test_fail_no_fixtures_folder(self):
        self.create_file(DocumentType.FINAL_SETTLEMENT, "tmp1.odt", b"testdata")
        call_command("load_templates", verbosity=0)
        self.assertFalse(Template.objects.exists())

    def test_fail_no_templates_folder(self):
        call_command("load_templates", verbosity=0)
        self.assertFalse(Template.objects.exists())
