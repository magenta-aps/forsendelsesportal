from unittest import TestCase

from django.http.request import HttpRequest
from login.util import get_request_ip


class UtilTest(TestCase):

    def test_x_forwarded_for(self):
        request = HttpRequest()
        request.META["HTTP_X_FORWARDED_FOR"] = "1.2.3.4,5.6.7.8"
        self.assertEqual(get_request_ip(request), "1.2.3.4")

    def test_remote_addr(self):
        request = HttpRequest()
        request.META["REMOTE_ADDR"] = "1.2.3.4"
        self.assertEqual(get_request_ip(request), "1.2.3.4")
