from common.templatetags.util_tags import concat, enum_label
from django.db.models import TextChoices
from django.test import TestCase


class TemplateTagTest(TestCase):

    def test_concat(self):
        self.assertEqual(concat("abc", "def"), "abcdef")
        self.assertNotEqual(concat("abc", "123"), "abcdef")

    def test_enum_label(self):
        class TestEnum(TextChoices):
            STATE1 = "1", "First"
            STATE2 = "2", "Second"

        self.assertEqual(enum_label(TestEnum, "1"), "First")
        self.assertEqual(enum_label(TestEnum, "2"), "Second")
        with self.assertRaises(ValueError):
            enum_label(TestEnum, "3")
