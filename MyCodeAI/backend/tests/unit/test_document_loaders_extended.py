"""Unit tests for Phase 2.2 extended document loaders (CSV, JSON, HTML) and regressions."""

from __future__ import annotations

import io
import json

import docx
import pytest

from backend.app.rag import loaders
from backend.app.rag.loaders import DocumentLoader, LoaderValidationError


def _loader() -> DocumentLoader:
    return DocumentLoader()


def test_csv_valid_bom_quoted_multiline_and_no_header() -> None:
    loader = _loader()

    # Standard CSV with headers, quoted commas, multiline quoted field, and UTF-8 BOM
    csv_bytes = (
        "\ufeffName,Department,Notes\n"
        'Alice,"Engineering, Core","Line 1\nLine 2"\n'
        "\n"
        "Bob,Sales,Ready\n"
    ).encode("utf-8")
    segs = loader.load_bytes(csv_bytes, filename="team.csv", document_id="d1")
    text = "\n".join(s.text for s in segs)
    assert "Name: Alice" in text
    assert "Department: Engineering, Core" in text
    assert "Line 1" in text and "Line 2" in text
    assert "Row 2: Name: Bob; Department: Sales; Notes: Ready" in text

    # Numeric-only CSV without headers uses deterministic Column N names
    no_hdr = b"10,20\n30,40\n"
    segs_nh = loader.load_bytes(no_hdr, filename="nums.csv", document_id="d2")
    text_nh = "\n".join(s.text for s in segs_nh)
    assert "Row 1: Column 1: 10; Column 2: 20" in text_nh


def test_csv_validation_and_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    loader = _loader()

    with pytest.raises(LoaderValidationError):
        loader.load_bytes(b"   \n", filename="empty.csv", document_id="d1")

    with pytest.raises(LoaderValidationError, match="valid UTF-8"):
        loader.load_bytes(b"\xff\xfe", filename="bad.csv", document_id="d1")

    # Excessive columns
    many_cols = (",".join(f"c{i}" for i in range(101)) + "\n").encode("utf-8")
    with pytest.raises(LoaderValidationError, match="column"):
        loader.load_bytes(many_cols, filename="wide.csv", document_id="d1")

    # Excessive rows
    monkeypatch.setattr(loaders, "MAX_CSV_ROWS", 2)
    rows = b"a,b\n1,2\n3,4\n5,6\n"
    with pytest.raises(LoaderValidationError, match="row"):
        loader.load_bytes(rows, filename="tall.csv", document_id="d1")

    # Extracted text limit
    monkeypatch.setattr(loaders, "MAX_CSV_ROWS", 10_000)
    monkeypatch.setattr(loaders, "MAX_EXTRACTED_CHARS", 20)
    with pytest.raises(LoaderValidationError, match="length"):
        loader.load_bytes(b"a,b\nhello,world_long_value\n", filename="big.csv", document_id="d1")


def test_json_valid_nested_unicode_and_primitives() -> None:
    loader = _loader()

    payload = {
        "title": "Café",
        "active": True,
        "notes": None,
        "items": [{"id": 1, "tags": ["a", "b"]}],
    }
    segs = loader.load_bytes(
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        filename="data.json",
        document_id="j1",
    )
    text = "\n".join(s.text for s in segs)
    assert "title: Café" in text
    assert "active: true" in text
    assert "notes: null" in text
    assert "items[0].tags[1]: b" in text

    # Primitive top-level value
    segs_prim = loader.load_bytes(b"42", filename="num.json", document_id="j2")
    assert segs_prim[0].text == "Value: 42"


def test_json_validation_and_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    loader = _loader()

    with pytest.raises(LoaderValidationError, match="Malformed JSON"):
        loader.load_bytes(b"{bad", filename="bad.json", document_id="j1")

    with pytest.raises(LoaderValidationError, match="valid UTF-8"):
        loader.load_bytes(b"\xff\xfe", filename="badutf8.json", document_id="j1")

    # Excessive nesting
    nested: dict = {}
    cur = nested
    for _ in range(25):
        cur["a"] = {}
        cur = cur["a"]
    with pytest.raises(LoaderValidationError, match="nesting depth"):
        loader.load_bytes(json.dumps(nested).encode("utf-8"), filename="deep.json", document_id="j1")

    # Excessive item count
    monkeypatch.setattr(loaders, "MAX_JSON_ITEMS", 3)
    with pytest.raises(LoaderValidationError, match="item count"):
        loader.load_bytes(b"[1, 2, 3, 4]", filename="many.json", document_id="j1")

    # Extracted text limit
    monkeypatch.setattr(loaders, "MAX_JSON_ITEMS", 10_000)
    monkeypatch.setattr(loaders, "MAX_EXTRACTED_CHARS", 10)
    with pytest.raises(LoaderValidationError, match="length"):
        loader.load_bytes(b'{"key": "very long value"}', filename="big.json", document_id="j1")


def test_html_extraction_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    loader = _loader()

    raw_html = (
        "<html><head><style>body{color:red}</style><script>alert(1)</script></head>"
        "<body><h1>Title &amp; Co</h1><p>Hello world.</p>"
        "<ul><li>Item 1</li><li>Item 2</li></ul>"
        "<table><tr><th>Col</th></tr><tr><td>Val</td></tr></table>"
        "<noscript>No JS</noscript><svg><text>Hidden</text></svg>"
        "</body></html>"
    ).encode("utf-8")

    segs = loader.load_bytes(raw_html, filename="page.html", document_id="h1")
    text = "\n".join(s.text for s in segs)
    assert "Title & Co" in text
    assert "Hello world." in text
    assert "Item 1" in text
    assert "Val" in text
    assert "alert(1)" not in text
    assert "color:red" not in text
    assert "No JS" not in text
    assert "Hidden" not in text

    # .htm extension & malformed HTML
    segs_htm = loader.load_bytes(b"<p>Unclosed <b>bold", filename="p.htm", document_id="h2")
    assert "Unclosed bold" in segs_htm[0].text

    # Empty HTML
    with pytest.raises(LoaderValidationError, match="no readable text"):
        loader.load_bytes(b"<script>x()</script>", filename="empty.html", document_id="h3")

    # Invalid UTF-8
    with pytest.raises(LoaderValidationError, match="valid UTF-8"):
        loader.load_bytes(b"\xff\xfe", filename="bad.html", document_id="h4")

    # Extracted text limit
    monkeypatch.setattr(loaders, "MAX_EXTRACTED_CHARS", 10)
    with pytest.raises(LoaderValidationError, match="length"):
        loader.load_bytes(b"<p>This is longer than ten chars</p>", filename="big.html", document_id="h5")


def test_existing_formats_and_unsupported_extensions() -> None:
    loader = _loader()

    assert loader.load_bytes(b"Hello TXT", filename="a.txt", document_id="t1")[0].text == "Hello TXT"
    assert loader.load_bytes(b"# Heading", filename="a.md", document_id="m1")[0].text == "# Heading"

    # DOCX paragraphs
    buf = io.BytesIO()
    d = docx.Document()
    d.add_paragraph("DOCX paragraph")
    d.save(buf)
    assert loader.load_bytes(buf.getvalue(), filename="a.docx", document_id="x1")[0].text == "DOCX paragraph"

    # Unsupported extension
    with pytest.raises(LoaderValidationError, match="Unsupported document type"):
        loader.load_bytes(b"data", filename="a.xlsx", document_id="u1")


def _make_docx_bytes(paragraphs: list[str], tables: list[list[list[str]]]) -> bytes:
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    for tbl in tables:
        if not tbl:
            continue
        t = d.add_table(rows=len(tbl), cols=len(tbl[0]))
        for r_i, row in enumerate(tbl):
            for c_i, val in enumerate(row):
                t.cell(r_i, c_i).text = val
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_docx_tables_unicode_empty_cells_and_no_header() -> None:
    loader = _loader()

    # Paragraph + two tables (with empty cells & Unicode)
    raw = _make_docx_bytes(
        ["Project Orion Technical Details"],
        [
            [
                ["Property", "Value"],
                ["Project Code", "ORION-7291"],
                ["Database", "PostgreSQL"],
                ["Notes", ""],
            ],
            [
                ["City", "Label"],
                ["Paris", "Café"],
            ],
        ],
    )
    segs = loader.load_bytes(raw, filename="orion.docx", document_id="dx1")
    text = "\n".join(s.text for s in segs)
    assert "Project Orion Technical Details" in text
    assert "Table 1" in text
    assert "Row 1: Property: Project Code | Value: ORION-7291" in text
    assert "Row 2: Property: Database | Value: PostgreSQL" in text
    assert "Table 2" in text
    assert "Row 1: City: Paris | Label: Café" in text

    # Numeric-only table without header row
    raw_nh = _make_docx_bytes([], [[["10", "20"], ["30", "40"]]])
    text_nh = "\n".join(s.text for s in loader.load_bytes(raw_nh, filename="nh.docx", document_id="dx2"))
    assert "Row 1: Column 1: 10 | Column 2: 20" in text_nh

    # Empty table only -> no extractable text
    raw_empty_tbl = _make_docx_bytes([], [[["", ""], ["", ""]]])
    with pytest.raises(LoaderValidationError, match="no extractable text"):
        loader.load_bytes(raw_empty_tbl, filename="et.docx", document_id="dx3")


def test_docx_table_limits_and_malformed(monkeypatch: pytest.MonkeyPatch) -> None:
    loader = _loader()

    # Malformed DOCX
    with pytest.raises(LoaderValidationError, match="Malformed or unreadable DOCX"):
        loader.load_bytes(b"PK\x03\x04not-a-valid-docx", filename="bad.docx", document_id="dx4")

    # Exceeding max tables
    monkeypatch.setattr(loaders, "MAX_DOCX_TABLES", 1)
    two_tbls = _make_docx_bytes([], [[["A", "B"], ["1", "2"]], [["C", "D"], ["3", "4"]]])
    with pytest.raises(LoaderValidationError, match="table count"):
        loader.load_bytes(two_tbls, filename="many_tbls.docx", document_id="dx5")

    # Exceeding max rows
    monkeypatch.setattr(loaders, "MAX_DOCX_TABLES", 50)
    monkeypatch.setattr(loaders, "MAX_DOCX_TABLE_ROWS", 2)
    three_rows = _make_docx_bytes([], [[["A", "B"], ["1", "2"], ["3", "4"]]])
    with pytest.raises(LoaderValidationError, match="row count"):
        loader.load_bytes(three_rows, filename="many_rows.docx", document_id="dx6")

    # Exceeding max extracted chars
    monkeypatch.setattr(loaders, "MAX_DOCX_TABLE_ROWS", 500)
    monkeypatch.setattr(loaders, "MAX_EXTRACTED_CHARS", 20)
    big_doc = _make_docx_bytes(["A paragraph longer than twenty characters"], [])
    with pytest.raises(LoaderValidationError, match="length"):
        loader.load_bytes(big_doc, filename="big.docx", document_id="dx7")
