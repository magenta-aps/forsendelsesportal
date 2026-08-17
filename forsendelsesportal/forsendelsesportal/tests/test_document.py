from forsendelsesportal.models import Document, DocumentBatch, DocumentType, Template
from forsendelsesportal.tests.base import DocumentTestMixin, TestCase


class DocumentTest(DocumentTestMixin, TestCase):

    def test_title(self):
        year = 2026
        document1 = Document(
            batch=DocumentBatch(template=Template(type=DocumentType.FINAL_SETTLEMENT)),
            tax_year=year,
        )
        self.assertEqual(document1.eboks_title, f"Slutopgørelse {year}")

        document2 = Document(
            batch=DocumentBatch(
                template=Template(type=DocumentType.ADVANCE_TAX_REGISTRATON)
            ),
            tax_year=year,
        )
        self.assertEqual(document2.eboks_title, f"Forskudsopgørelse {year}")

        document3 = Document(
            batch=DocumentBatch(
                template=Template(type=DocumentType.INFORMATION_LETTER)
            ),
            tax_year=year,
        )
        self.assertEqual(document3.eboks_title, f"Informationsbrev {year}")

        document4 = Document(
            batch=DocumentBatch(template=Template(type=DocumentType.TAX_CARD)),
            tax_year=year,
        )
        self.assertEqual(document4.eboks_title, f"Skattekort {year}")

        document5 = Document(
            batch=DocumentBatch(template=Template(type=DocumentType.TAX_RETURN)),
            tax_year=year,
        )
        self.assertEqual(document5.eboks_title, f"Returopgørelse {year}")

        document6 = Document(
            batch=DocumentBatch(template=Template(type="nonexisting")), tax_year=year
        )
        with self.assertRaises(ValueError) as ctx:
            document6.eboks_title
        self.assertEqual(
            str(ctx.exception),
            "Document type 'nonexisting' is not a valid DocumentType",
        )
