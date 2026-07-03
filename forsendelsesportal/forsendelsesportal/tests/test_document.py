from forsendelsesportal.tests.base import DocumentTestMixin, TestCase


class DocumentTest(DocumentTestMixin, TestCase):

    def test_checksum(self):
        self.assertEqual(
            self.document1.file_checksum,
            b"\xc7\xbe\x1e\xd9\x02\xfb\x8d\xd4\xd4\x89\x97\xc6E/]~P"
            b"\x9f\xbc\xdb\xe2\x80\x8b\x16\xbc\xf4\xed\xceL\x07\xd1N",
        )
