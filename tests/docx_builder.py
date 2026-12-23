"""Build small Word files with made-up rules, so tests never need 3GPP text."""

import io
import zipfile
from typing import Any

import docx
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


def new_document() -> Any:
    document = docx.Document()
    for name in ("B1", "B2", "B3", "PL", "NO", "toc 1", "toc 2", "toc 3", "H6"):
        document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    return document


def track(paragraph: Any, kind: str, text: str) -> None:
    """Append a tracked insertion ("ins") or deletion ("del") to a paragraph."""
    change, run = OxmlElement(f"w:{kind}"), OxmlElement("w:r")
    node = OxmlElement("w:t" if kind == "ins" else "w:delText")
    node.text = text
    node.set(qn("xml:space"), "preserve")
    run.append(node)
    change.append(run)
    paragraph._p.append(change)


def cover(document: Any, **fields: str) -> None:
    table = document.add_table(rows=0, cols=2)
    for label, value in fields.items():
        cells = table.add_row().cells
        cells[0].text, cells[1].text = label.replace("_", " "), value


def zipped(document: Any, name: str = "cr.docx") -> bytes:
    inner, outer = io.BytesIO(), io.BytesIO()
    document.save(inner)
    with zipfile.ZipFile(outer, "w") as archive:
        archive.writestr(name, inner.getvalue())
    return outer.getvalue()
