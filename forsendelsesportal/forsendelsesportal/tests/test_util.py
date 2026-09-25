from unittest import TestCase

from forsendelsesportal.util import dict_merge


class UtilTest(TestCase):
    def test_dict_merge(self):
        self.assertEqual(
            dict_merge({"a": 1, "b": 2}, {"a": None, "b": 3, "c": 4}),
            {"a": 1, "b": 3, "c": 4},
        )
