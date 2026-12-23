"""Layout-aware PDF to markdown conversion.

Glyph-level text extraction has no notion of layout: headings come out as
ordinary lines, tables collapse into a stream of cell values and a two-column
page is read straight across the gutter. This converter rebuilds the structure
from what the PDF does record, namely where each word sits and in which font:

* headings   - lines set larger than the body text, in bold, or in capitals
* tables     - ruled tables found by pdfplumber, plus borderless ones inferred
               from rows of aligned cells; both are emitted as pipe tables
* columns    - a two-column page is read down the left column, then the right
* lists      - bullet and numbered lines, with their wrapped continuation lines
* paragraphs - wrapped lines rejoined, words hyphenated across lines repaired

It is heuristic. Text inside figures comes through as stray lines, and scanned
PDFs, which have no text layer to work from, are rejected with a clear message
rather than converted to empty markdown.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

from docintake.conversion.base import IntakeError

Word = dict[str, Any]
Span = tuple[float, float]
# The gap between two columns: right edge of the left one, left edge of the right one.
Gutter = tuple[float, float]

_BOLD_FONT = re.compile(r"bold|black|heavy|semib|demi|medi|cmbx", re.IGNORECASE)
_BULLET = re.compile(r"^(?:[•●◦▪■‣∙○]|[-–*])\s+(?=\S)")
_NUMBERED = re.compile(r"^(\d{1,3})[.)]\s+(?=\S)")
_SECTION_NUMBER = re.compile(r"^((?:\d{1,2}|[A-Z])(?:\.\d{1,2})*)\.?\s+(?=[A-Z])")
_PAGE_NUMBER = re.compile(r"^(?:page\s+)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?$", re.IGNORECASE)
_SENTENCE_END = (".", ":", "?", "!")

# Words whose bottoms lie within this many points share a line.
_ROW_TOLERANCE = 2.5
# A heading is set at least this much larger than the body text.
_HEADING_SCALE = 1.15
# Gaps wider than this many ems separate words that belong together (a word
# space) from the columns of a page, and from the cells of a table row.
_WORD_GAP = 0.9
_CELL_GAP = 1.6
# A ruled "table" with fewer filled cells than this is a drawing, not a table.
_MIN_TABLE_FILL = 0.5


@dataclass
class Line:
    text: str
    size: float
    bold: bool
    font: str
    x0: float
    x1: float
    top: float
    bottom: float
    # The line split at wide gaps. Three or more cells mark a table row.
    cells: list[str] = field(default_factory=list)
    spans: list[Span] = field(default_factory=list)

    @property
    def tabular(self) -> bool:
        return len(self.cells) >= 3


@dataclass
class Table:
    rows: list[list[str]]
    top: float


Block = Line | Table


@dataclass
class Page:
    blocks: list[Block]
    height: float


class PdfLayoutConverter:
    name = "pdf-layout"
    formats = frozenset({"pdf"})

    def convert(self, path: Path) -> str:
        import pdfplumber

        try:
            pdf = pdfplumber.open(path)
        except Exception as exc:
            raise IntakeError(f"The PDF could not be opened: {exc}") from exc

        with pdf:
            if not pdf.pages:
                raise IntakeError("The PDF has no pages.")
            raw = [_read_page(page) for page in pdf.pages]

        # A page that is mostly a figure can hide its own gutter. If the rest
        # of the document is set in two columns, that page is too.
        gutters = [gutter for _, _, gutter, _ in raw if gutter is not None]
        text_pages = sum(1 for words, _, _, _ in raw if words)
        shared: Gutter | None = None
        if len(gutters) >= max(2, 0.4 * text_pages):
            shared = (
                statistics.median(left for left, _ in gutters),
                statistics.median(right for _, right in gutters),
            )
        pages = [
            Page(reading_order(words, tables, gutter or shared), height)
            for words, tables, gutter, height in raw
        ]

        characters = sum(
            len(block.text) for page in pages for block in page.blocks if isinstance(block, Line)
        )
        has_table = any(isinstance(block, Table) for page in pages for block in page.blocks)
        if characters < max(40, 15 * len(pages)) and not has_table:
            raise IntakeError(
                "This PDF has no text layer (it looks like a scan). "
                "Run it through OCR first, then upload the result."
            )
        return render(pages)


# --- Page extraction ----------------------------------------------------------


def _read_page(page: Any) -> tuple[list[Word], list[Table], Gutter | None, float]:
    # Rotated text (a margin watermark, a sideways axis label) is not part of
    # the reading flow, and its characters would land in the middle of lines.
    page = page.filter(lambda obj: obj.get("object_type") != "char" or obj.get("upright", True))

    tables: list[tuple[tuple[float, float, float, float], Table]] = []
    for found in page.find_tables():
        rows = _clean_table(found.extract())
        if _is_real_table(rows):
            tables.append((found.bbox, Table(rows=rows, top=float(found.bbox[1]))))

    words = [
        word
        for word in page.extract_words(
            extra_attrs=["fontname", "size"], x_tolerance=2, y_tolerance=2
        )
        if word["text"].strip() and not any(_inside(word, bbox) for bbox, _ in tables)
    ]
    return words, [table for _, table in tables], find_gutter(words), float(page.height)


def _inside(word: Word, bbox: tuple[float, float, float, float]) -> bool:
    x = (word["x0"] + word["x1"]) / 2
    y = (word["top"] + word["bottom"]) / 2
    return bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]


def _clean_table(raw: list[list[str | None]]) -> list[list[str]]:
    rows = [[" ".join((cell or "").split()) for cell in row] for row in raw]
    rows = [row for row in rows if any(row)]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    keep = [i for i in range(width) if any(row[i] for row in rows)]
    return [[row[i] for i in keep] for row in rows]


def _is_real_table(rows: list[list[str]]) -> bool:
    """Boxes in a diagram also form a grid; a real table has its cells filled."""
    if len(rows) < 2 or len(rows[0]) < 2:
        return False
    cells = [cell for row in rows for cell in row]
    return sum(1 for cell in cells if cell) >= _MIN_TABLE_FILL * len(cells)


def _rows(words: list[Word]) -> list[list[Word]]:
    """Group words into lines by baseline, each line ordered left to right."""
    rows: list[list[Word]] = []
    anchor: float | None = None
    for word in sorted(words, key=lambda w: (w["bottom"], w["x0"])):
        if anchor is None or word["bottom"] - anchor > _ROW_TOLERANCE:
            rows.append([])
            anchor = word["bottom"]
        rows[-1].append(word)
    return [sorted(row, key=lambda w: w["x0"]) for row in rows]


def _groups(row: list[Word], gap_ems: float) -> list[list[Word]]:
    """Split a line wherever the gap between two words exceeds `gap_ems`."""
    groups = [[row[0]]]
    for word in row[1:]:
        if word["x0"] - groups[-1][-1]["x1"] <= gap_ems * word["size"]:
            groups[-1].append(word)
        else:
            groups.append([word])
    return groups


def _segments(row: list[Word]) -> list[Span]:
    """Runs of words separated by no more than an ordinary word space."""
    return [(group[0]["x0"], group[-1]["x1"]) for group in _groups(row, _WORD_GAP)]


def find_gutter(words: list[Word]) -> Gutter | None:
    """Return the gutter of a two-column page, or None for a single column.

    The signature of a second column is many lines that start at the same x in
    the middle of the page and run most of the way to the right margin. Lines
    that merely have a gap in them (a right-aligned date, a borderless table)
    fail one of those two tests.
    """
    rows = _rows(words)
    if len(rows) < 10:
        return None
    segments = [segment for row in rows for segment in _segments(row)]
    x_min = min(s[0] for s in segments)
    x_max = max(s[1] for s in segments)
    width = x_max - x_min
    if width < 200:
        return None

    starts = Counter(
        round(s[0] / 2) for s in segments if x_min + 0.40 * width <= s[0] <= x_min + 0.70 * width
    )
    if not starts:
        return None
    right_edge = starts.most_common(1)[0][0] * 2
    minimum_lines = max(6, 0.2 * len(rows))

    right = [s for s in segments if abs(s[0] - right_edge) <= 3]
    left = [s for s in segments if s[1] < right_edge - 3]
    if len(right) < minimum_lines or len(left) < minimum_lines:
        return None

    left_edge = statistics.quantiles([s[1] for s in left], n=10)[-1]
    if right_edge - left_edge < 5:
        return None
    # Prose fills its column; table cells and aligned labels do not.
    if statistics.median(s[1] - s[0] for s in right) < 0.5 * (x_max - right_edge):
        return None
    if statistics.median(s[1] - s[0] for s in left) < 0.5 * (left_edge - x_min):
        return None
    return left_edge, float(right_edge)


def reading_order(words: list[Word], tables: list[Table], gutter: Gutter | None) -> list[Block]:
    """Order a page's lines and tables the way a person would read them."""
    rows = _rows(words)
    elements: list[tuple[float, list[Word] | Table]] = [
        (min(word["top"] for word in row), row) for row in rows
    ]
    elements += [(table.top, table) for table in tables]
    elements.sort(key=lambda pair: pair[0])

    if gutter is None:
        return [el if isinstance(el, Table) else _line(el) for _, el in elements]

    middle = sum(gutter) / 2
    blocks: list[Block] = []
    left: list[Word] = []
    right: list[Word] = []

    def flush_columns() -> None:
        for side in (left, right):
            blocks.extend(_line(row) for row in _rows(side))
            side.clear()

    for _, element in elements:
        if isinstance(element, Table):
            flush_columns()
            blocks.append(element)
        elif _spans_page(_segments(element), gutter):
            flush_columns()
            blocks.append(_line(element))
        else:
            for word in element:
                (left if (word["x0"] + word["x1"]) / 2 < middle else right).append(word)
    flush_columns()
    return blocks


def _spans_page(segments: list[Span], gutter: Gutter) -> bool:
    """Whether a line on a two-column page belongs to neither column."""
    middle = sum(gutter) / 2
    if any(x0 < middle - 2 and x1 > middle + 2 for x0, x1 in segments):
        # Text runs through the gutter: a title, an abstract.
        return True
    on_left = sum(1 for _, x1 in segments if x1 <= middle)
    on_right = len(segments) - on_left
    if not (on_left and on_right):
        return False
    if on_left >= 2 and on_right >= 2:
        # Several cells on each side: a row of a table as wide as the page.
        return True
    # Three cells in all is a table row too, unless one of them is simply a
    # line of the right-hand column, which starts where that column does.
    starts_right_column = any(abs(x0 - gutter[1]) <= 4 for x0, _ in segments)
    return len(segments) >= 3 and not starts_right_column


def _text(words: list[Word]) -> str:
    parts = [words[0]["text"]]
    for previous, word in pairwise(words):
        # A font change inside a word (small capitals, a superscript) splits it
        # into pieces that touch; those are glued back without a space.
        touching = word["x0"] - previous["x1"] < 0.12 * max(previous["size"], word["size"])
        parts.append(("" if touching else " ") + word["text"])
    return "".join(parts).strip()


def _line(row: list[Word]) -> Line:
    weight = sum(len(word["text"]) for word in row)
    bold = sum(len(word["text"]) for word in row if _BOLD_FONT.search(word["fontname"]))
    fonts: Counter[str] = Counter()
    for word in row:
        fonts[word["fontname"]] += len(word["text"])
    cells = _groups(row, _CELL_GAP)
    return Line(
        text=_text(row),
        size=sum(len(word["text"]) * word["size"] for word in row) / weight,
        bold=bold >= 0.9 * weight,
        font=fonts.most_common(1)[0][0],
        x0=row[0]["x0"],
        x1=row[-1]["x1"],
        top=min(word["top"] for word in row),
        bottom=max(word["bottom"] for word in row),
        cells=[_text(cell) for cell in cells],
        spans=[(cell[0]["x0"], cell[-1]["x1"]) for cell in cells],
    )


# --- Rendering ----------------------------------------------------------------


@dataclass
class _Open:
    """The paragraph, list item or heading currently being assembled."""

    kind: str
    prefix: str
    text: str
    first: Line
    last: Line
    lines: int = 1


def render(pages: list[Page]) -> str:
    lines = [block for page in pages for block in page.blocks if isinstance(block, Line)]
    if not lines:
        return "\n\n".join(
            _table_markdown(block.rows)
            for page in pages
            for block in page.blocks
            if isinstance(block, Table)
        )

    body = _body_size(lines)
    noise = _margin_noise(pages)
    # The document title is the largest text on the first page that has any.
    first_page = next(
        (
            [b for b in page.blocks if isinstance(b, Line) and _is_large(b, body)]
            for page in pages
            if any(isinstance(b, Line) for b in page.blocks)
        ),
        [],
    )
    title_size = max((_bucket(line.size) for line in first_page), default=0.0)
    style = _Style(
        body=body,
        body_font=_body_font(lines),
        title_lines=frozenset(id(line) for line in first_page if _bucket(line.size) == title_size),
        bold_is_signal=sum(line.bold for line in lines) < 0.3 * len(lines),
    )

    out: list[str] = []
    current: _Open | None = None
    table_rows: list[Line] = []

    def close() -> None:
        nonlocal current
        if current is not None:
            text = _literal(current.text) if current.kind == "paragraph" else current.text
            out.append(current.prefix + text)
            current = None
        if table_rows:
            out.append(_aligned_rows_markdown(table_rows))
            table_rows.clear()

    for page in pages:
        new_page = True
        for block in page.blocks:
            if isinstance(block, Table):
                close()
                out.append(_table_markdown(block.rows))
                continue
            if not block.text or id(block) in noise:
                continue

            if table_rows and not new_page and _extends_table(table_rows[-1], block):
                table_rows.append(block)
                continue
            if block.tabular:
                close()
                table_rows.append(block)
                new_page = False
                continue

            level = _heading_level(block, style)
            bullet = _BULLET.match(block.text)
            numbered = _NUMBERED.match(block.text)

            if level:
                prefix = "#" * level + " "
                if (
                    current is not None
                    and current.kind == "heading"
                    and current.prefix == prefix
                    and not new_page
                    and not table_rows
                    and 0 <= block.top - current.last.bottom <= 0.8 * block.size
                ):
                    current.text += " " + block.text
                    current.last = block
                else:
                    close()
                    current = _Open("heading", prefix, block.text, block, block)
            elif bullet:
                close()
                current = _Open("item", "- ", block.text[bullet.end() :], block, block)
            elif numbered:
                close()
                prefix = f"{numbered.group(1)}. "
                current = _Open("item", prefix, block.text[numbered.end() :], block, block)
            elif current is not None and not table_rows and _continues(current, block, new_page):
                current.text = _join(current.text, block.text)
                current.last = block
                current.lines += 1
            else:
                close()
                current = _Open("paragraph", "", block.text, block, block)
            new_page = False
    close()
    return "\n\n".join(_merge_list_items(out))


def _bucket(size: float) -> float:
    return round(size * 2) / 2


def _body_size(lines: list[Line]) -> float:
    sizes: Counter[float] = Counter()
    for line in lines:
        sizes[_bucket(line.size)] += len(line.text)
    return sizes.most_common(1)[0][0]


def _reads_as_title(text: str) -> bool:
    """Whether a line has the makeup of a title rather than of data or a figure label."""
    core = _SECTION_NUMBER.sub("", text)
    letters = sum(char.isalpha() for char in core)
    digits = sum(char.isdigit() for char in core)
    return bool(re.search(r"[^\W\d_]{3,}", core)) and digits <= 0.3 * (letters + digits)


def _is_large(line: Line, body: float) -> bool:
    return (
        line.size >= body * _HEADING_SCALE
        and len(line.text) <= 150
        and not line.tabular
        and _reads_as_title(line.text)
    )


@dataclass(frozen=True)
class _Style:
    """What ordinary text looks like in this document."""

    body: float
    body_font: str
    title_lines: frozenset[int]
    bold_is_signal: bool


def _body_font(lines: list[Line]) -> str:
    fonts: Counter[str] = Counter()
    for line in lines:
        fonts[line.font] += len(line.text)
    return fonts.most_common(1)[0][0]


def _heading_level(line: Line, style: _Style) -> int:
    text = line.text
    # "2 Related Work" sits above "2.1 Feature-based Approaches".
    numbering = _SECTION_NUMBER.match(text)
    numbered_level = min(2 + numbering.group(1).count("."), 4) if numbering else 0
    if _is_large(line, style.body):
        if id(line) in style.title_lines:
            return 1
        return numbered_level or 2
    if len(text) > 90 or text.endswith((".", ",", ";", "-")) or not _reads_as_title(text):
        return 0
    letters = sum(char.isalpha() for char in text)
    in_bold = style.bold_is_signal and line.bold
    # Capitals alone only count in the document's own typeface: labels inside
    # figures are often capitalised too, but set in a different font.
    in_capitals = (
        letters >= 4
        and len(text) <= 60
        and text == text.upper()
        and (line.bold or line.font == style.body_font)
    )
    if not (in_bold or in_capitals):
        return 0
    return numbered_level or 3


def _extends_table(previous: Line, line: Line) -> bool:
    """Whether `line` is the next row of the borderless table ending in `previous`."""
    return len(line.cells) >= 2 and 0 <= line.top - previous.bottom <= 1.5 * previous.size


def _continues(current: _Open, line: Line, new_page: bool) -> bool:
    """Whether `line` is the next line of the block being assembled."""
    if current.kind == "heading":
        return False
    previous = current.last
    if abs(line.size - previous.size) > 0.7:
        return False
    gap = line.top - previous.bottom
    if new_page or gap < -2:
        # The text moved to the next column or page. It is the same paragraph
        # only if the previous line stopped mid-sentence.
        return not previous.text.rstrip().endswith(_SENTENCE_END) and line.text[:1].islower()
    if gap > 0.7 * previous.size:
        return False
    if current.kind == "item":
        # Wrapped list lines usually hang to the right of the bullet. Some
        # producers wrap them flush with it instead; then a line belongs to the
        # item only if it visibly carries on mid-sentence.
        if line.x0 > current.first.x0 + 2:
            return True
        mid_sentence = not previous.text.rstrip().endswith(_SENTENCE_END)
        return mid_sentence and line.text[:1].islower() and line.x0 > current.first.x0 - 2
    if current.lines == 1 and line.font != previous.font:
        # "Company | City" then "Job title" in italics: two lines, not one paragraph.
        return False
    # An indented line after the first one opens a new paragraph.
    return not (current.lines >= 2 and line.x0 > previous.x0 + 8)


def _join(text: str, addition: str) -> str:
    last_word = text.rsplit(" ", 1)[-1]
    if re.fullmatch(r"[A-Za-z]{2,}-", last_word) and addition[:1].islower():
        return text[:-1] + addition
    return text + " " + addition


def _merge_list_items(blocks: list[str]) -> list[str]:
    """Join consecutive list items into one markdown list."""

    def is_item(line: str) -> bool:
        return line.startswith("- ") or bool(_NUMBERED.match(line))

    merged: list[str] = []
    for block in blocks:
        if (
            merged
            and "\n\n" not in block
            and is_item(block)
            and is_item(merged[-1].split("\n")[-1])
        ):
            merged[-1] += "\n" + block
        else:
            merged.append(block)
    return merged


def _margin_noise(pages: list[Page]) -> set[int]:
    """Identify running headers, footers and page numbers."""
    noise: set[int] = set()
    repeated: defaultdict[str, list[Line]] = defaultdict(list)
    for page in pages:
        for block in page.blocks:
            if not isinstance(block, Line):
                continue
            in_margin = block.bottom < 0.08 * page.height or block.top > 0.92 * page.height
            if not in_margin:
                continue
            if _PAGE_NUMBER.match(block.text):
                noise.add(id(block))
            else:
                repeated[re.sub(r"\d+", "#", block.text.lower())].append(block)
    threshold = max(3, len(pages) // 2)
    for group in repeated.values():
        if len(group) >= threshold:
            noise.update(id(line) for line in group)
    return noise


def _literal(text: str) -> str:
    """Escape a leading character that markdown would read as a heading, quote or table."""
    return "\\" + text if text[:1] in "#>|" else text


def _aligned_rows_markdown(rows: list[Line]) -> str:
    """Render rows of aligned cells: a borderless table, or one spaced-out line."""
    if len(rows) == 1:
        return _literal(" · ".join(rows[0].cells))

    # The fullest row defines the columns; cells of the other rows go to the
    # column they line up with, whether that is by left edge, right edge or centre.
    columns = max(rows, key=lambda row: len(row.cells)).spans

    def column_of(span: Span) -> int:
        def distance(i: int) -> float:
            a, b = columns[i]
            return min(abs(span[0] - a), abs(span[1] - b), abs(sum(span) - a - b) / 2)

        return min(range(len(columns)), key=distance)

    table: list[list[str]] = []
    for row in rows:
        placed = [""] * len(columns)
        for cell, span in zip(row.cells, row.spans, strict=True):
            index = column_of(span)
            placed[index] = f"{placed[index]} {cell}".strip()
        table.append(placed)
    return _table_markdown(table)


def _table_markdown(rows: list[list[str]]) -> str:
    def row_markdown(row: list[str]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |"

    separator = "| " + " | ".join(["---"] * len(rows[0])) + " |"
    return "\n".join([row_markdown(rows[0]), separator, *map(row_markdown, rows[1:])])
