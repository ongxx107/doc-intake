"""The format router and the converters, on real files of every supported kind."""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document
from fpdf import FPDF

from docintake.conversion import (
    IntakeError,
    default_registry,
    format_of,
    normalize_markdown,
    read_text_file,
    verify_signature,
)
from docintake.conversion.markdown_fixes import promote_table_headers, structure_slides
from docintake.conversion.pdf import PdfLayoutConverter

REGISTRY = default_registry()


def convert(path: Path) -> str:
    route, converter = REGISTRY.route_for(format_of(path.name))
    assert route == "convert"
    return normalize_markdown(converter.convert(path))


# --- Routing ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "route", "converter"),
    [
        ("report.docx", "convert", "markitdown"),
        ("deck.PPTX", "convert", "markitdown"),
        ("sheet.xlsx", "convert", "markitdown"),
        ("page.html", "convert", "markitdown"),
        ("paper.pdf", "convert", "pdf-layout"),
        ("notes.md", "native", None),
        ("notes.txt", "native", None),
        ("photo.png", "unsupported", None),
        ("archive.tar.gz", "unsupported", None),
        ("README", "unsupported", None),
    ],
)
def test_a_file_is_routed_by_its_extension(filename, route, converter):
    found_route, found_converter = REGISTRY.route_for(format_of(filename))

    assert found_route == route
    assert (found_converter.name if found_converter else None) == converter


def test_the_capability_table_lists_every_format_once():
    capabilities = REGISTRY.capabilities()

    formats = [capability.format for capability in capabilities]
    assert len(formats) == len(set(formats))
    assert set(formats) == set(REGISTRY.supported_formats())
    assert {c.format for c in capabilities if c.route == "native"} == {"md", "markdown", "txt"}


def test_a_file_whose_content_contradicts_its_extension_is_rejected(tmp_path):
    fake_pdf = tmp_path / "report.pdf"
    fake_pdf.write_text("This is plain text, not a PDF.")
    old_word = tmp_path / "legacy.docx"
    old_word.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    binary_text = tmp_path / "notes.txt"
    binary_text.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    empty = tmp_path / "empty.md"
    empty.write_bytes(b"")

    with pytest.raises(IntakeError, match="not a PDF"):
        verify_signature("pdf", fake_pdf)
    with pytest.raises(IntakeError, match="not a valid docx"):
        verify_signature("docx", old_word)
    with pytest.raises(IntakeError, match="binary data"):
        verify_signature("txt", binary_text)
    with pytest.raises(IntakeError, match="empty"):
        verify_signature("md", empty)


def test_text_files_are_read_in_the_encodings_windows_tools_produce(tmp_path):
    for encoding in ("utf-8", "utf-8-sig", "utf-16", "cp1252"):
        path = tmp_path / f"{encoding}.txt"
        path.write_bytes("Café prices rose 5 €".encode(encoding))

        verify_signature("txt", path)  # UTF-16 is full of NUL bytes and still text
        assert read_text_file(path) == "Café prices rose 5 €", encoding


# --- Markdown fixes -----------------------------------------------------------


def test_a_table_with_an_empty_header_row_gets_its_first_row_promoted():
    converted = "|  |  |\n| --- | --- |\n| Region | Revenue |\n| North | 10 |"

    assert promote_table_headers(converted) == "| Region | Revenue |\n| --- | --- |\n| North | 10 |"


def test_a_table_with_a_real_header_is_left_alone():
    table = "| Region | Revenue |\n| --- | --- |\n| North | 10 |"

    assert promote_table_headers(table) == table


def test_normalising_removes_what_the_database_and_reader_do_not_want():
    messy = "Title\x00\r\n\r\n\r\n\r\nBody   \r\nline\x0bbreak\n\n\n"

    assert normalize_markdown(messy) == "Title\n\nBody\nline\nbreak\n"


def test_slides_nest_under_the_deck_title_and_bullets_become_a_list():
    converted = (
        "<!-- Slide number: 1 -->\n# Roadmap\nA subtitle\n\n"
        "<!-- Slide number: 2 -->\n# Plans\nFirst point\nSecond point\n\n"
        "### Notes:\nRemember to mention pricing\nand the timeline"
    )

    assert normalize_markdown(structure_slides(converted)) == (
        "# Roadmap\n\n<!-- Slide number: 1 -->\n\nA subtitle\n\n"
        "## Plans\n\n<!-- Slide number: 2 -->\n\n- First point\n- Second point\n\n"
        "### Notes:\n\nRemember to mention pricing\nand the timeline\n"
    )


# --- The sample documents -----------------------------------------------------


def test_word_keeps_its_title_headings_table_and_list(samples):
    markdown = convert(samples["docx"])

    assert markdown.startswith("# Q3 2026 Business Review\n")
    assert "\n## Regional results\n" in markdown
    assert "| Region | Q3 revenue (EUR k) | Q2 revenue (EUR k) | Growth |\n| --- |" in markdown
    assert "| Iberia | 410 | 300 | 36.7% |" in markdown
    assert "\n* Harbor stopped ingesting data" in markdown


def test_word_without_a_title_style_keeps_its_heading_levels(tmp_path):
    document = Document()
    document.add_heading("Meeting notes", level=1)
    document.add_heading("Decisions", level=2)
    document.add_paragraph("Ship it on Friday.")
    path = tmp_path / "notes.docx"
    document.save(str(path))

    markdown = convert(path)

    assert markdown.startswith("# Meeting notes\n")
    assert "\n## Decisions\n" in markdown


def test_powerpoint_becomes_an_outline_with_slide_numbers_and_tables(samples):
    markdown = convert(samples["pptx"])

    assert markdown.startswith("# Product Roadmap 2027\n\n<!-- Slide number: 1 -->")
    assert "## Kestrel S3\n\n<!-- Slide number: 3 -->\n\n- Adds a nitrate sensor" in markdown
    assert "| Kestrel S3 prototype | Priya Nair | February 2027 |" in markdown


def test_excel_gives_one_table_per_sheet(samples):
    markdown = convert(samples["xlsx"])

    assert "## Pipeline\n| Account | Region | Owner |" in markdown
    assert "| Fjordline Aquaculture | Nordics | Daniel Okafor | Renewal at risk | 85 | 610 |" in (
        markdown
    )
    assert "## By region\n| Region | Open deals | Value (EUR k) |" in markdown


def test_html_keeps_structure_and_drops_markup(samples):
    markdown = convert(samples["html"])

    assert markdown.startswith("# Customer interview: Fjordline Aquaculture\n")
    assert "\n## Renewal risk\n" in markdown
    assert "1. An automatic wiper" in markdown
    assert "> We bought these" in markdown
    assert "<p>" not in markdown and "<title>" not in markdown


def test_pdf_layout_recovers_headings_lists_and_ruled_tables(samples):
    markdown = convert(samples["pdf"])

    assert markdown.startswith("# Kestrel S2 Water Quality Buoy\n")
    assert "\n## Measurement specifications\n" in markdown
    assert "| Parameter | Range | Accuracy |\n| --- | --- | --- |" in markdown
    assert "| Dissolved oxygen | 0 to 20 mg/L | +/- 0.1 mg/L |" in markdown
    # A bullet that wraps onto a second line stays one list item.
    assert (
        "- On-board storage keeps 72 hours of readings when the network or the platform is "
        "unavailable, and uploads them once the link returns."
    ) in markdown
    # Paragraph lines are joined back into flowing text.
    assert "measures water quality continuously and reports it over LoRaWAN." in markdown


# --- PDF layout ---------------------------------------------------------------


def test_two_columns_are_read_one_after_the_other(tmp_path):
    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.set_font("Helvetica", "", 10)
    for i in range(14):
        y = 30 + i * 5
        pdf.set_xy(20, y)
        pdf.cell(80, 5, f"Left column line {i} runs on to fill the width.")
        pdf.set_xy(110, y)
        pdf.cell(80, 5, f"Right column line {i} runs on to fill the width.")
    path = tmp_path / "columns.pdf"
    pdf.output(str(path))

    markdown = PdfLayoutConverter().convert(path)

    assert markdown.index("Left column line 13") < markdown.index("Right column line 0")
    assert "Left column line 0 runs on to fill the width. Left column line 1" in markdown


def test_page_numbers_are_dropped(tmp_path):
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(False)
    for page in range(1, 4):
        pdf.add_page()
        pdf.set_font("Helvetica", "", 11)
        pdf.set_xy(20, 30)
        pdf.cell(0, 6, f"Body text of page {page} with something to say.")
        pdf.set_xy(100, 285)
        pdf.cell(0, 6, str(page))
    path = tmp_path / "numbered.pdf"
    pdf.output(str(path))

    lines = PdfLayoutConverter().convert(path).split("\n")

    assert not any(line.strip() in {"1", "2", "3"} for line in lines)
    assert any("Body text of page 3" in line for line in lines)


def test_a_pdf_without_a_text_layer_is_refused_with_advice(tmp_path):
    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.rect(20, 20, 120, 80, style="F")  # stands in for a scanned page image
    path = tmp_path / "scan.pdf"
    pdf.output(str(path))

    with pytest.raises(IntakeError, match=r"no text layer.*OCR"):
        PdfLayoutConverter().convert(path)


def test_a_corrupt_pdf_is_an_intake_error_not_a_crash(tmp_path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7\nthis is not really a pdf\n%%EOF")

    with pytest.raises(IntakeError):
        PdfLayoutConverter().convert(path)
