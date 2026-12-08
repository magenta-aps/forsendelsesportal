import os.path
import shutil
import subprocess
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import List, Tuple
from unittest.mock import MagicMock, patch

from lxml import etree
from unittest_parametrize import ParametrizedTestCase, parametrize

from forsendelsesportal.exceptions import IncorrectODTException, TemplateRenderError
from forsendelsesportal.odt import ODTUtil
from forsendelsesportal.tests.base import TestCase
from forsendelsesportal.util import omit


class ODTUtilTest(ParametrizedTestCase, TestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.resources_dir = Path(os.path.dirname(__file__)) / "resources"
        cls.base_context = {
            "cpr": "0000000001",
            "name": None,
            "smart": True,
            "country_code": "GL",
            "amount": Decimal("1234.56"),
            "generated_date": date.today(),
        }

    @parametrize("op", [("==",), ("EQ",)])
    def test_condition_parser_eq(self, op):
        self.assertTrue(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": "bar"})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": "bat"})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": "Bar"})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f"foo {op} bar").eval(
                {"foo": "hej", "bar": "hej"}
            )
        )
        self.assertTrue(ODTUtil.condition_parser.parse(f"foo {op} 3").eval({"foo": 3}))
        self.assertTrue(
            ODTUtil.condition_parser.parse(f"foo {op} 3.14").eval(
                {"foo": Decimal("3.14")}
            )
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f"foo {op} true").eval({"foo": True})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": 3})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(f"foo {op} 3").eval({"foo": "bar"})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f"foo {op} false").eval({"foo": False})
        )

    @parametrize("op", [("!=",), ("NEQ",)])
    def test_condition_parser_neq(self, op):
        self.assertFalse(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": "bar"})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": "bat"})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": "Bar"})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(f"foo {op} bar").eval(
                {"foo": "hej", "bar": "hej"}
            )
        )
        self.assertFalse(ODTUtil.condition_parser.parse(f"foo {op} 3").eval({"foo": 3}))
        self.assertFalse(
            ODTUtil.condition_parser.parse(f"foo {op} 3.14").eval(
                {"foo": Decimal("3.14")}
            )
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(f"foo {op} true").eval({"foo": True})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": 3})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f"foo {op} 3").eval({"foo": "bar"})
        )

    @parametrize("op", [(">"), ("G",)])
    def test_condition_parser_gt(self, op):
        self.assertTrue(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 5}))
        self.assertFalse(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 4}))
        self.assertFalse(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 3}))
        self.assertFalse(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": 3})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f"foo {op} 3").eval({"foo": Decimal("3.14")})
        )

    @parametrize("op", [(">="), ("GEQ",)])
    def test_condition_parser_gte(self, op):
        self.assertTrue(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 5}))
        self.assertTrue(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 4}))
        self.assertFalse(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 3}))
        self.assertFalse(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": 3})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(f"foo {op} 3").eval({"foo": Decimal("3.14")})
        )

    @parametrize("op", [("<"), ("L",)])
    def test_condition_parser_lt(self, op):
        self.assertFalse(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 5}))
        self.assertFalse(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 4}))
        self.assertTrue(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 3}))
        self.assertFalse(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": 3})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(f"foo {op} 3").eval({"foo": Decimal("3.14")})
        )

    @parametrize("op", [("<="), ("LEQ",)])
    def test_condition_parser_lte(self, op):
        self.assertFalse(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 5}))
        self.assertTrue(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 4}))
        self.assertTrue(ODTUtil.condition_parser.parse(f"foo {op} 4").eval({"foo": 3}))
        self.assertFalse(
            ODTUtil.condition_parser.parse(f'foo {op} "bar"').eval({"foo": 3})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(f"foo {op} 3").eval({"foo": Decimal("3.14")})
        )

    def test_condition_parser_and(self):
        self.assertTrue(
            ODTUtil.condition_parser.parse('foo == "bar" AND num == 42').eval(
                {"foo": "bar", "num": 42}
            )
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse('foo == "bar" AND num == 42').eval(
                {"foo": "bar", "num": 43}
            )
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse('foo == "bar" AND num == 42').eval(
                {"foo": "bat", "num": 43}
            )
        )

    def test_condition_parser_or(self):
        self.assertTrue(
            ODTUtil.condition_parser.parse('foo == "bar" OR num == 42').eval(
                {"foo": "bar", "num": 42}
            )
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse('foo == "bar" OR num == 42').eval(
                {"foo": "bar", "num": 43}
            )
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse('foo == "bar" OR num == 42').eval(
                {"foo": "bat", "num": 43}
            )
        )

    def test_condition_parser_xor(self):
        self.assertFalse(
            ODTUtil.condition_parser.parse('foo == "bar" XOR num == 42').eval(
                {"foo": "bar", "num": 42}
            )
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse('foo == "bar" XOR num == 42').eval(
                {"foo": "bar", "num": 43}
            )
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse('foo == "bat" XOR num == 43').eval(
                {"foo": "bar", "num": 43}
            )
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse('foo == "bar" XOR num == 42').eval(
                {"foo": "bat", "num": 43}
            )
        )

    def test_condition_parser_not(self):
        self.assertFalse(
            ODTUtil.condition_parser.parse('foo == "bar" AND NOT num == 42').eval(
                {"foo": "bar", "num": 42}
            )
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse('foo == "bar" AND NOT num == 43').eval(
                {"foo": "bar", "num": 42}
            )
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse('foo == "bar" AND NOT num == 43').eval(
                {"foo": "bat", "num": 42}
            )
        )

    def test_condition_parser_paren(self):
        self.assertTrue(
            ODTUtil.condition_parser.parse(
                'foo == "bar" AND (num == 42 OR num == 43)'
            ).eval({"foo": "bar", "num": 42})
        )
        self.assertTrue(
            ODTUtil.condition_parser.parse(
                'foo == "bar" AND (num == 42 OR num == 43)'
            ).eval({"foo": "bar", "num": 43})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(
                'foo == "bar" AND NOT (num == 42 OR num == 43)'
            ).eval({"foo": "bar", "num": 43})
        )
        self.assertFalse(
            ODTUtil.condition_parser.parse(
                'foo == "bar" AND (num == 42 OR num == 43)'
            ).eval({"foo": "bat", "num": 42})
        )

    def test_replace_with_text(self):
        root = etree.fromstring("<parent>Start<child/>End</parent>")
        child = root.xpath("//child")[0]
        ODTUtil.replace_with_text(child, "Middle")
        self.assertEqual(etree.tostring(root), b"<parent>StartMiddleEnd</parent>")

        root = etree.fromstring("<parent>Start<child1/>Middle1<child2/>End</parent>")
        child = root.xpath("//child2")[0]
        ODTUtil.replace_with_text(child, "Middle2")
        self.assertEqual(
            etree.tostring(root), b"<parent>Start<child1/>Middle1Middle2End</parent>"
        )

        root = etree.fromstring("<parent>Start<child1/><child2/>End</parent>")
        child = root.xpath("//child2")[0]
        ODTUtil.replace_with_text(child, "Middle")
        self.assertEqual(
            etree.tostring(root), b"<parent>Start<child1/>MiddleEnd</parent>"
        )

        expected_line_break = (
            "<ns0:line-break "
            'xmlns:ns0="urn:oasis:names:tc:opendocument:xmlns:text:1.0"/>'
        )

        root = etree.fromstring("<parent><child1/><child2/>End</parent>")
        child = root.xpath("//child1")[0]
        ODTUtil.replace_with_text(child, "Start\nMiddle")
        self.assertEqual(
            etree.tostring(root),
            f"<parent>Start{expected_line_break}Middle<child2/>End</parent>".encode(
                "utf-8"
            ),
        )

        root = etree.fromstring("<parent>Start<child1/><child2/>End</parent>")
        child = root.xpath("//child2")[0]
        ODTUtil.replace_with_text(child, "Middle1\nMiddle2")
        self.assertEqual(
            etree.tostring(root),
            f"<parent>Start<child1/>Middle1{expected_line_break}"
            f"Middle2End</parent>".encode("utf-8"),
        )

    @classmethod
    def get_odt_xml(cls, filename):
        with zipfile.ZipFile(filename, "r") as zip_in:
            return etree.fromstring(zip_in.read("content.xml"))

    def test_render_incorrect_template(self):
        with self.assertRaises(IncorrectODTException) as ctx:
            ODTUtil.render_template(
                self.resources_dir / "templates" / "template.failing.odt",
                {
                    "test1": {"name": "Lars", "smart": False},
                    "test2": {"name": "Peter", "smart": True},
                },
            )
        self.assertEqual(
            str(ctx.exception),
            "ODT file does not contain content.xml in its zip structure",
        )

    def test_render_incorrect_template_single(self):
        with (
            self.assertRaises(IncorrectODTException) as ctx,
            zipfile.ZipFile(
                self.resources_dir / "templates" / "template.failing.odt", "r"
            ) as zip_in,
        ):
            # Get other files, store in list
            file_buffer: List[Tuple[zipfile.ZipInfo, bytes]] = []
            for item in zip_in.infolist():
                file_buffer.append((item, zip_in.read(item.filename)))

            ODTUtil.render_single(
                file_buffer,
                {
                    "test1": {"name": "Lars", "smart": False},
                    "test2": {"name": "Peter", "smart": True},
                },
                Path("/tmp/out.odt"),
            )
        self.assertEqual(
            str(ctx.exception),
            "Missing content.xml from input data",
        )

    def test_load_incorrect_template_to_memory(self):
        with self.assertRaises(IncorrectODTException) as ctx:
            ODTUtil.load_to_memory(
                self.resources_dir / "templates" / "template.failing.odt"
            )
        self.assertEqual(
            str(ctx.exception),
            "ODT file does not contain content.xml in its zip structure",
        )

    def test_render_template(self):
        self.create_storage_dir()
        output_dir, output_files = ODTUtil.render_template(
            self.resources_dir / "templates" / "template.odt",
            {
                "test1": {
                    "cpr": "0000000001",
                    "name": "Lars",
                    "smart": True,
                    "country_code": "GL",
                    "amount": Decimal("1234.56"),
                    "generated_date": date.today(),
                },
                "test2": {
                    "cpr": "0000000002",
                    "name": "Peter",
                    "smart": False,
                    "country_code": "DK",
                    "amount": Decimal("1234.56"),
                    "generated_date": date.today(),
                },
            },
        )
        try:
            self.assertEqual(len(os.listdir(output_dir.name)), 2)
            xml1 = self.get_odt_xml(output_files["test1"])
            self.assertEqual(
                len(xml1.xpath("//text:span[text()='Lars']", namespaces=ODTUtil.NS)), 1
            )
            self.assertEqual(
                len(xml1.xpath("//text:span[text()='Peter']", namespaces=ODTUtil.NS)), 0
            )
            self.assertEqual(
                len(
                    xml1.xpath(
                        "//text:*[text()='Vis/skjul tekst: Hej Lars']",
                        namespaces=ODTUtil.NS,
                    )
                ),
                1,
            )
            self.assertEqual(
                len(
                    xml1.xpath(
                        "//text:*[text()='Vis/skjul tekst: Du er ikke Lars']",
                        namespaces=ODTUtil.NS,
                    )
                ),
                0,
            )
            self.assertEqual(
                len(
                    xml1.xpath(
                        "//text:p[text()='Dette afsnit er skjult for Lars']",
                        namespaces=ODTUtil.NS,
                    )
                ),
                0,
            )
            self.assertEqual(
                len(
                    xml1.xpath(
                        "//text:p[text()='Kan ses af alle']", namespaces=ODTUtil.NS
                    )
                ),
                1,
            )

            xml2 = self.get_odt_xml(output_files["test2"])
            self.assertEqual(
                len(xml2.xpath("//text:span[text()='Lars']", namespaces=ODTUtil.NS)), 0
            )
            self.assertEqual(
                len(xml2.xpath("//text:span[text()='Peter']", namespaces=ODTUtil.NS)), 2
            )
            self.assertEqual(
                len(
                    xml2.xpath(
                        "//text:*[text()='Vis/skjul tekst: Hej Lars']",
                        namespaces=ODTUtil.NS,
                    )
                ),
                0,
            )
            self.assertEqual(
                len(
                    xml2.xpath(
                        "//text:*[text()='Vis/skjul tekst: Du er ikke Lars']",
                        namespaces=ODTUtil.NS,
                    )
                ),
                1,
            )
            self.assertEqual(
                len(
                    xml2.xpath(
                        "//text:p[text()='Dette afsnit er skjult for Lars. ']",
                        namespaces=ODTUtil.NS,
                    )
                ),
                1,
            )
            section = xml2.xpath(
                "//text:p[text()='Dette afsnit er skjult for Lars. ']",
                namespaces=ODTUtil.NS,
            )[0]
            self.assertEqual(section.getchildren()[0].text, "Det ses nu af ")
            self.assertEqual(section.getchildren()[1].text, "Peter")
            self.assertEqual(
                len(
                    xml2.xpath(
                        "//text:p[text()='Kan ses af alle']", namespaces=ODTUtil.NS
                    )
                ),
                1,
            )
        finally:
            output_dir.cleanup()

    def test_render_template_date(self):
        output_dir, output_files = ODTUtil.render_template(
            self.resources_dir / "templates" / "template.odt",
            {
                "test1": {
                    **self.base_context,
                    "name": date(year=2026, month=10, day=1),
                }
            },
        )
        xml1 = self.get_odt_xml(output_files["test1"])
        self.assertEqual(
            len(
                xml1.xpath(
                    "//text:span[text()='1. oktober 2026']", namespaces=ODTUtil.NS
                )
            ),
            2,
        )

    def test_render_template_none(self):
        output_dir, output_files = ODTUtil.render_template(
            self.resources_dir / "templates" / "template.odt",
            {"test1": {**self.base_context, "name": None}},
        )
        xml1 = self.get_odt_xml(output_files["test1"])
        self.assertEqual(
            len(xml1.xpath("//text:span[not(text())]", namespaces=ODTUtil.NS)), 2
        )

    def test_render_template_incomplete_context_field(self):
        context = omit(self.base_context, "name")
        key_string = ", ".join(["'" + key + "'" for key in sorted(context.keys())])
        with self.assertRaises(TemplateRenderError) as ctx:
            ODTUtil.render_template(
                self.resources_dir / "templates" / "template.odt",
                {"test1": context},
            )
        self.assertEqual(
            str(ctx.exception),
            "Template defines variable 'name', "
            "but this variable was not found in context. "
            f"Context defines variables: [{key_string}]",
        )

    def test_render_template_incomplete_context_conditional(self):
        context = omit(self.base_context, "smart")
        key_string = ", ".join(["'" + key + "'" for key in sorted(context.keys())])
        with self.assertRaises(TemplateRenderError) as ctx:
            ODTUtil.render_template(
                self.resources_dir / "templates" / "template.odt",
                {"test1": context},
            )
        self.assertEqual(
            str(ctx.exception),
            "Template defines condition 'smart == true', "
            "but a variable herein was not found in context. "
            f"Context defines variables: [{key_string}]",
        )

    def test_render_template_incomplete_context_section(self):
        context = omit(self.base_context, "country_code")
        key_string = ", ".join(["'" + key + "'" for key in sorted(context.keys())])
        with self.assertRaises(TemplateRenderError) as ctx:
            ODTUtil.render_template(
                self.resources_dir / "templates" / "template.odt",
                {"test1": context},
            )
        self.assertEqual(
            str(ctx.exception),
            "Template defines condition 'country_code != \"GL\"', "
            "but a variable herein was not found in context. "
            f"Context defines variables: [{key_string}]",
        )

    def test_to_pdf(self):
        rendered_odt = self.resources_dir / "templates" / "template.rendered.odt"
        rendered_pdf = self.resources_dir / "templates" / "template.rendered.pdf"
        odt_path_map = {"template.rendered": rendered_odt}
        specified_out_dir = Path(TemporaryDirectory().name)
        specified_out_dir.mkdir(exist_ok=True)
        try:
            with patch.object(subprocess, "run") as subprocess_mock:
                subprocess_mock.return_value.returncode = 0

                def run(*args, **kwargs):
                    pdf_file = specified_out_dir / "template.rendered.pdf"
                    pdf_file.touch()
                    shutil.copy(rendered_pdf, pdf_file)
                    returnvalue = MagicMock()
                    returnvalue.returncode = 0
                    return returnvalue

                subprocess_mock.side_effect = run
                out_dir, pdf_path_map = ODTUtil.to_pdf(odt_path_map, specified_out_dir)
                subprocess_mock.assert_called_with(
                    [
                        "libreoffice",
                        "--headless",
                        "--convert-to",
                        "pdf:writer_pdf_Export:"
                        '{"SelectPdfVersion":{"type":"long","value":"3"}}',
                        "--outdir",
                        str(out_dir),
                        *[str(path) for path in odt_path_map.values()],
                        "2>&1",
                    ],
                    capture_output=True,
                )
                self.assertEqual(
                    pdf_path_map,
                    {"template.rendered": out_dir / "template.rendered.pdf"},
                )
                self.assertEqual(out_dir, specified_out_dir)
        finally:
            if specified_out_dir.is_dir():
                for file in specified_out_dir.iterdir():
                    file.unlink()
                specified_out_dir.rmdir()

    def test_to_pdf_fail(self):
        rendered_odt = self.resources_dir / "templates" / "template.rendered.odt"
        odt_path_map = {"template.rendered": rendered_odt}
        specified_out_dir = Path(TemporaryDirectory().name)
        specified_out_dir.mkdir(exist_ok=True)
        try:
            with patch.object(subprocess, "run") as subprocess_mock:
                subprocess_mock.return_value.returncode = 0

                def run(*args, **kwargs):
                    returnvalue = MagicMock()
                    returnvalue.returncode = 0
                    return returnvalue

                subprocess_mock.side_effect = run
                out_dir, pdf_path_map = ODTUtil.to_pdf(odt_path_map, specified_out_dir)
                subprocess_mock.assert_called_with(
                    [
                        "libreoffice",
                        "--headless",
                        "--convert-to",
                        "pdf:writer_pdf_Export:"
                        '{"SelectPdfVersion":{"type":"long","value":"3"}}',
                        "--outdir",
                        str(out_dir),
                        *[str(path) for path in odt_path_map.values()],
                        "2>&1",
                    ],
                    capture_output=True,
                )
                self.assertEqual(
                    pdf_path_map,
                    {},
                )
                self.assertEqual(out_dir, specified_out_dir)
        finally:
            if specified_out_dir.is_dir():
                specified_out_dir.rmdir()

    def test_get_fields(self):
        with self.assertRaises(IncorrectODTException):
            ODTUtil.get_fields(
                self.resources_dir / "templates" / "template.failing.odt"
            )
        self.assertEqual(
            ODTUtil.get_fields(self.resources_dir / "templates" / "template.odt"),
            {
                "cpr": str,
                "name": str,
                "amount": float,
                "smart": str,
                "generated_date": str,
            },
        )

    def test_get_all_operands(self):
        var = ODTUtil.Variable("foo")
        string = ODTUtil.String("bar")
        boolean = ODTUtil.Bool("true")
        self.assertEqual(
            list(ODTUtil.get_all_operands(ODTUtil.Equal(var, string))), [var, string]
        )
        self.assertEqual(
            list(ODTUtil.get_all_operands(ODTUtil.Not(boolean))), [boolean]
        )
