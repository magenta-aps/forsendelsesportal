from unittest import TestCase

from django.http import HttpResponseRedirect

from forsendelsesportal.util import ResponseThen, dict_merge


class UtilTest(TestCase):
    def test_dict_merge(self):
        self.assertEqual(
            dict_merge({"a": 1, "b": 2}, {"a": None, "b": 3, "c": 4}),
            {"a": 1, "b": 3, "c": 4},
        )


class ResponseThenTest(TestCase):
    def test_response_then(self):
        foo = {"bar": False}

        def run():
            foo["bar"] = True

        response = ResponseThen(HttpResponseRedirect("/"), run)
        response.close()
        self.assertTrue(foo["bar"])
