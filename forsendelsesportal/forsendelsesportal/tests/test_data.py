from forsendelsesportal.data import DafoCompany, DafoPerson
from forsendelsesportal.tests.base import TestCase
from forsendelsesportal.util import omit


class DafoPersonTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.person = DafoPerson(
            cpr="1234567890",
            first_name="Test",
            last_name="Testersen",
            address="Testvej 1",
            post_code=1234,
            city="Testby",
            municipality_code=123,
            municipality_name="TESTOMRÅDE",
            country_code="TEST",
        )

    def test_id(self):
        self.assertEqual(self.person.id, "1234567890")

    def test_fullname(self):
        self.assertEqual(self.person.full_name, "Test Testersen")

    def test_municipality(self):
        self.assertEqual(self.person.municipality_name, "Testområde")

        person = DafoPerson(
            **{
                **omit(self.person.to_dict(base=True), "municipality_name"),
                "municipality_name": "",
            }
        )
        self.assertEqual(person.municipality_name, "")

    def test_address_lines(self):
        self.assertEqual(self.person.address_lines, "Testvej 1\n1234  Testby")
        self.person.address = ""
        self.assertIsNone(self.person.address_lines)


class DafoCompanyTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = DafoCompany(
            cvr="12345678",
            name="TestFirma",
            address="Testvej 1",
            post_code=1234,
            post_box=123,
            city="Testby",
            municipality_code=123,
            municipality_name="TESTOMRÅDE",
            country_code="TEST",
        )

    def test_id(self):
        self.assertEqual(self.company.id, "12345678")

    def test_municipality(self):
        self.assertEqual(self.company.municipality_name, "Testområde")

        company = DafoCompany(
            **{
                **omit(self.company.to_dict(), "municipality_name"),
                "municipality_name": "",
            }
        )
        self.assertEqual(company.municipality_name, "")
