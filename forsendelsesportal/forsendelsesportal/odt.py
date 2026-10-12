import json
import re
import subprocess
import zipfile
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from typing import Any, Dict, List, Tuple

from django.conf import settings
from django.template import defaultfilters
from lxml import etree
from lxml.etree import Element, QName, _Element
from openexpressions.ExpressionNodes import (
    BinOp,
    ExpressionNode,
    Int,
    Operand,
    Paren,
    UnOp,
    Var,
)
from openexpressions.Parser import Parser
from project.util import strtobool

from forsendelsesportal.exceptions import IncorrectODTException, TemplateRenderError


class ODTUtil:

    NS = {
        "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
        "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
        "number": "urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0",
        "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
        "ooow": "http://openoffice.org/2004/writer",
    }

    @staticmethod
    def ns_attr(namespace: str, attr_name: str) -> str:
        return "{" + ODTUtil.NS[namespace] + "}" + attr_name

    name_attr: str
    style_name_attr: str
    style_data_style_name_attr: str
    number_decimal_places_attr: str
    number_grouping_attr: str
    condition_attr: str
    display_attr: str
    true_attr: str
    false_attr: str

    @staticmethod
    def replace_with_text(element: Element, text: str):
        lines = text.split("\n")
        parent = element.getparent()
        idx = parent.index(element)
        lines[-1] += element.tail or ""
        parent.remove(element)

        if idx == 0:
            parent.text = (parent.text or "") + lines[0]
        else:
            parent[idx - 1].tail = (parent[idx - 1].tail or "") + lines[0]

        for i, line in enumerate(lines[1:]):
            lb = Element(QName(ODTUtil.NS["text"], "line-break"))
            lb.tail = line
            parent.insert(idx + i, lb)

    class String(Operand):
        identifier = r"\"[^\"]*\""

        def __init__(self, image: str):
            super().__init__(image[1:-1])

        def eval(self, context=None):
            return self.val

    class Dec(Operand):
        identifier = r"\d*\.\d+"  # TODO: Skal vi bruge komma i stedet for punktum?

        def __init__(self, image: str):
            super().__init__(Decimal(image))

        def eval(self, context=None):
            return self.val

    class Variable(Var):
        # Make sure other char token (reserved names)
        # are not mistaken for a variable name
        identifier = (
            r"(?!EQ|NEQ|G|GEQ|L|LEQ|NOT|AND|OR|XOR|true|True|false|False)"
            + Var.identifier
        )

    class Bool(Operand):
        identifier = r"(true|false)"

        def __init__(self, image: str):
            super().__init__(strtobool(image))

        def eval(self, context=None):
            return self.val

    # Operators according to
    # https://help.libreoffice.org/latest/en-US/text/swriter/02/14020000.html
    class Equal(BinOp):
        identifier = r"EQ|=="

        def eval(self, context=None):
            left = self.left.eval(context)
            right = self.right.eval(context)
            return left == right

    class NotEqual(BinOp):
        identifier = r"NEQ|!="

        def eval(self, context=None):
            left = self.left.eval(context)
            right = self.right.eval(context)
            return left != right

    class Greater(BinOp):
        identifier = r"G|>"

        def eval(self, context=None):
            left = self.left.eval(context)
            right = self.right.eval(context)
            try:
                return left > right
            except TypeError:
                return False

    class GreaterEqual(BinOp):
        identifier = r"GEQ|>="

        def eval(self, context=None):
            left = self.left.eval(context)
            right = self.right.eval(context)
            try:
                return left >= right
            except TypeError:
                return False

    class Less(BinOp):
        identifier = r"L|<"

        def eval(self, context=None):
            left = self.left.eval(context)
            right = self.right.eval(context)
            try:
                return left < right
            except TypeError:
                return False

    class LessEqual(BinOp):
        identifier = r"LEQ|<="

        def eval(self, context=None):
            left = self.left.eval(context)
            right = self.right.eval(context)
            try:
                return left <= right
            except TypeError:
                return False

    class Not(UnOp):
        identifier = r"NOT|!"

        def eval(self, context=None):
            return not self.expr.eval(context)

    class And(BinOp):
        identifier = r"AND"

        def eval(self, context=None):
            return self.left.eval(context) and self.right.eval(context)

    class Or(BinOp):
        identifier = r"OR"

        def eval(self, context=None):
            return self.left.eval(context) or self.right.eval(context)

    class Xor(BinOp):
        identifier = r"XOR"

        def eval(self, context=None):
            return bool(self.left.eval(context)) != bool(self.right.eval(context))

    condition_parser = Parser(
        mode="empty",
        custom_operands=(Variable, Bool, String, Int, Dec),
        custom_operators=(
            (Equal, 50, False),
            (NotEqual, 50, False),
            (GreaterEqual, 50, False),
            (Greater, 50, False),
            (LessEqual, 50, False),
            (Less, 50, False),
            (Not, 700, False),
            (Xor, 800, False),
            (And, 900, False),
            (Or, 1000, False),
            (Paren, 10000, False),
        ),
    )

    @staticmethod
    def get_all_operands(condition: ExpressionNode):
        if isinstance(condition, BinOp):
            yield from ODTUtil.get_all_operands(condition.left)
            yield from ODTUtil.get_all_operands(condition.right)
        elif isinstance(condition, UnOp):
            yield from ODTUtil.get_all_operands(condition.expr)
        elif isinstance(condition, Operand):
            yield condition
        return  # pragma: no cover

    content_filenames = ("content.xml", "styles.xml")

    @staticmethod
    def render_single(
        odt_data: List[Tuple[zipfile.ZipInfo, bytes]],
        context: Dict[str, Any],
        out_filename: Path,
    ):
        root_bases: Dict[str, _Element | None] = {}
        content_items: Dict[str, zipfile.ZipInfo | None] = {}

        for item, buffer in odt_data:
            if item.filename in ODTUtil.content_filenames:
                root_bases[item.filename] = etree.fromstring(buffer)
                content_items[item.filename] = item

        for content_filename in ODTUtil.content_filenames:
            if (
                root_bases.get(content_filename) is None
                or content_items.get(content_filename) is None
            ):
                raise IncorrectODTException(
                    f"Missing {content_filename} from input data"
                )

        with zipfile.ZipFile(out_filename, "w") as zip_out:
            # Write other files to new zip
            for item, buffer in odt_data:
                if item.filename not in ODTUtil.content_filenames:
                    zip_out.writestr(item, buffer)

            for content_filename in ODTUtil.content_filenames:
                root_base = root_bases[content_filename]
                assert root_base is not None
                content_item = content_items[content_filename]
                assert content_item is not None
                # Copy and modify ElementTree
                root = deepcopy(root_base)

                # Get number formatting specification
                number_styles = {}
                for el in root.xpath("//number:number-style", namespaces=ODTUtil.NS):
                    style_key = el.get(ODTUtil.style_name_attr)
                    style_el = el.xpath("number:number", namespaces=ODTUtil.NS)
                    if style_el is not None:  # pragma: no branch
                        decimal_places = (
                            style_el[0].get(ODTUtil.number_decimal_places_attr) or 0
                        )
                        grouping = (
                            style_el[0].get(ODTUtil.number_grouping_attr) or "false"
                        )
                        number_styles[style_key] = {
                            "decimal_places": int(decimal_places),
                            "grouping": strtobool(grouping, False),
                        }

                # Get placeholder fields, check that variable is
                # declared and in context, and substitute with context value
                for field in root.xpath("//text:user-field-get", namespaces=ODTUtil.NS):
                    variable_name = field.get(ODTUtil.name_attr)
                    if variable_name in context:
                        style_name = field.get(ODTUtil.style_data_style_name_attr)
                        number_style = (
                            number_styles.get(style_name) if style_name else None
                        )
                        variable_value: str = ODTUtil.variable_value_to_string(
                            context[variable_name], number_style
                        )
                    else:
                        raise TemplateRenderError(
                            f"Template defines variable '{variable_name}', "
                            f"but this variable was not found in context. "
                            f"Context defines variables: "
                            f"{sorted(list(context.keys()))}"
                        )
                    ODTUtil.replace_with_text(field, variable_value)

                # Find conditional texts, evaluate condition,
                # and substitute with true-value or false-value
                for field in root.xpath(
                    "//text:conditional-text", namespaces=ODTUtil.NS
                ):
                    condition = field.get(ODTUtil.condition_attr)
                    condition = re.sub("^ooow:", "", condition)
                    true_val = field.get(ODTUtil.true_attr)
                    false_val = field.get(ODTUtil.false_attr)
                    try:
                        outcome = ODTUtil.condition_parser.parse(condition).eval(
                            context
                        )
                    except Exception as e:
                        if (
                            e.args[0] == "Attempting to evaluate variable "
                            "with no definition in context"
                        ):
                            raise TemplateRenderError(
                                f"Template defines condition '{condition}', "
                                f"but a variable herein was not found in context. "
                                f"Context defines variables: "
                                f"{sorted(list(context.keys()))}"
                            )
                        raise  # pragma: no cover

                    ODTUtil.replace_with_text(field, true_val if outcome else false_val)

                for field in root.xpath(
                    "//text:section[@text:display='condition']",
                    namespaces=ODTUtil.NS,
                ):
                    condition = field.get(ODTUtil.condition_attr)
                    condition = re.sub("^ooow:", "", condition)
                    try:
                        outcome = ODTUtil.condition_parser.parse(condition).eval(
                            context
                        )
                    except Exception as e:
                        if (
                            e.args[0] == "Attempting to evaluate variable "
                            "with no definition in context"
                        ):
                            raise TemplateRenderError(
                                f"Template defines condition '{condition}', "
                                f"but a variable herein was not found in context. "
                                f"Context defines variables: "
                                f"{sorted(list(context.keys()))}"
                            )
                        raise  # pragma: no cover

                    if outcome:
                        # Condition is true, hide section
                        field.getparent().remove(field)
                    else:
                        # Condition is false, show section
                        field.attrib.pop(ODTUtil.condition_attr, None)
                        field.attrib.pop(ODTUtil.display_attr, None)

                # Write modified xml tree to content.xml in output zipfile
                zip_out.writestr(
                    content_item,
                    etree.tostring(root, xml_declaration=True, encoding="UTF-8"),
                )

    @staticmethod
    def render_template(
        odt_path: Path,
        contexts: Dict[str, Dict[str, Any]],
    ) -> Tuple[TemporaryDirectory, Dict[str, Path]]:
        # Output will be a TemporaryDirectory with
        # one odt file for each item in `contexts`, named by the keys of that dict.
        # Make sure you call cleanup() on the output dir after
        # you've copied the files to where you need them.

        out_dir = TemporaryDirectory(dir=settings.MEDIA_ROOT)
        out_files = {}

        with zipfile.ZipFile(odt_path, "r") as zip_in:
            for content_filename in ODTUtil.content_filenames:
                if content_filename not in zip_in.namelist():
                    raise IncorrectODTException(
                        f"ODT file does not contain {content_filename} "
                        f"in its zip structure"
                    )

            # Get other files, store in list
            file_buffer: List[Tuple[zipfile.ZipInfo, bytes]] = []
            for item in zip_in.infolist():
                file_buffer.append((item, zip_in.read(item.filename)))

            for key, context in contexts.items():
                out_filename = Path(out_dir.name) / f"{key}.odt"
                ODTUtil.render_single(file_buffer, context, out_filename)
                out_files[key] = out_filename

        return out_dir, out_files

    # See doc at
    # https://help.libreoffice.org/latest/en-US/text/shared/guide/pdf_params.html
    pdf_spec = json.dumps(
        {"SelectPdfVersion": {"type": "long", "value": "3"}},  # PDF/A-3b,
        separators=(",", ":"),
    )

    @staticmethod
    def variable_value_to_string(
        value: Any, number_style: Dict[str, Any] | None
    ) -> str:
        if value is None:
            return ""
        if type(value) in (date, datetime):
            # Important: Here we explicitly convert datetimes to only show the date part
            return defaultfilters.date(value, "j. F Y")
        if type(value) in (Decimal, float) and number_style is not None:
            decimals = number_style["decimal_places"]
            tsep = "_" if number_style["grouping"] else ""
            return f"{value:{tsep}.{decimals}f}".replace(".", ",").replace("_", ".")
        return str(value)

    @staticmethod
    def to_pdf(
        odt_path_map: Dict[str, Path],
    ) -> Tuple[TemporaryDirectory, Dict[str, Path]]:
        out_dir = TemporaryDirectory(dir=settings.MEDIA_ROOT)
        print("convert to pdf:")
        print(f"odt_paths: {odt_path_map.values()} -> {out_dir.name}")
        retries = 5
        while retries > 0:  # pragma: no branch
            retries -= 1
            process: CompletedProcess = subprocess.run(
                [
                    "libreoffice",
                    "--headless",
                    "--convert-to",
                    f"pdf:writer_pdf_Export:{ODTUtil.pdf_spec}",
                    "--outdir",
                    out_dir.name,
                    *[str(path) for path in odt_path_map.values() if path.exists()],
                    "2>&1",
                ],
                capture_output=True,
            )
            print(
                f"{odt_path_map.values()}\n  stdout: {process.stdout}\n"
                f"stderr: {process.stderr}\nreturncode: {process.returncode}"
            )
            if process.returncode == 0:  # pragma: no branch
                break

        pdf_path_map: Dict[str, Path] = {}
        pdf_dir_path = Path(out_dir.name)
        for key, odt_path in odt_path_map.items():
            pdf_path = pdf_dir_path / (odt_path.name.rsplit(".", 1)[0] + ".pdf")
            pdf_path_map[key] = pdf_path
        print(
            f"A pdf_out_dir {pdf_dir_path} "
            f"{'exists' if pdf_dir_path.exists() else 'does not exist'}"
        )
        if pdf_dir_path.is_dir():  # pragma: no cover
            files = list(pdf_dir_path.iterdir())
            for file in files:
                print(f"    {file}")
            if len(files) == 0:
                print("    NO FILES")
        return out_dir, pdf_path_map

    @staticmethod
    def get_fields(odt_path: Path) -> Dict[str, type]:
        name_attr = ODTUtil.ns_attr("text", "name")
        type_attr = ODTUtil.ns_attr("office", "value-type")
        condition_attr = ODTUtil.ns_attr("text", "condition")
        type_map = {
            "string": str,
            "float": float,
        }
        declared_variables: Dict[str, type] = {}
        with zipfile.ZipFile(odt_path, "r") as zip_in:
            for content_filename in ODTUtil.content_filenames:
                if content_filename not in zip_in.namelist():
                    raise IncorrectODTException(
                        f"ODT file does not contain {content_filename} in "
                        f"its zip structure"
                    )

                # Get ElementTree from content.xml
                root: _Element = etree.fromstring(zip_in.read(content_filename))

                # Get declared variables in document
                for field in root.xpath(
                    "//text:user-field-decl", namespaces=ODTUtil.NS
                ):
                    field_name = field.get(name_attr)
                    field_type_str = field.get(type_attr)
                    field_type = type_map.get(field_type_str, str)
                    declared_variables[field_name] = field_type

                # Get variables used in conditionals
                for field in root.xpath(
                    "//text:conditional-text", namespaces=ODTUtil.NS
                ):
                    condition = field.get(condition_attr)
                    condition = re.sub("^ooow:", "", condition)
                    parsed_condition = ODTUtil.condition_parser.parse(condition)
                    for operand in filter(
                        lambda operand: isinstance(operand, ODTUtil.Variable),
                        ODTUtil.get_all_operands(parsed_condition),
                    ):
                        # TODO: Get variable type based on its comparisons?
                        field_name = operand.val
                        if field_name not in declared_variables:
                            field_type = str
                            declared_variables[field_name] = field_type

        return declared_variables

    @staticmethod
    def load_to_memory(odt_path: Path) -> List[Tuple[zipfile.ZipInfo, bytes]]:
        with zipfile.ZipFile(odt_path, "r") as zip_in:
            for content_filename in ODTUtil.content_filenames:
                if content_filename not in zip_in.namelist():
                    raise IncorrectODTException(
                        f"ODT file does not contain {content_filename} "
                        f"in its zip structure"
                    )
            return [(item, zip_in.read(item.filename)) for item in zip_in.infolist()]


ODTUtil.name_attr = ODTUtil.ns_attr("text", "name")
ODTUtil.style_name_attr = ODTUtil.ns_attr("style", "name")
ODTUtil.style_data_style_name_attr = ODTUtil.ns_attr("style", "data-style-name")
ODTUtil.number_decimal_places_attr = ODTUtil.ns_attr("number", "decimal-places")
ODTUtil.number_grouping_attr = ODTUtil.ns_attr("number", "grouping")
ODTUtil.condition_attr = ODTUtil.ns_attr("text", "condition")
ODTUtil.display_attr = ODTUtil.ns_attr("text", "display")
ODTUtil.true_attr = ODTUtil.ns_attr("text", "string-value-if-true")
ODTUtil.false_attr = ODTUtil.ns_attr("text", "string-value-if-false")
