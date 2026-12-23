"""Office documents and web formats, converted locally with MarkItDown."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from docintake.conversion.base import IntakeError
from docintake.conversion.markdown_fixes import structure_slides

# Word's "Title" style is the document's title, and "Heading 1" the sections
# under it. The default mapping drops the first and makes the second top-level;
# this one keeps the outline the author built. Style names are matched in both
# spellings Word has used.
_TITLED_DOCX_STYLES = "\n".join(
    ["p[style-name='Title'] => h1:fresh"]
    + [
        f"p[style-name='{name} {level}'] => h{level + 1}:fresh"
        for level in range(1, 6)
        for name in ("heading", "Heading")
    ]
)
_TITLE_STYLE_NAME = re.compile(rb'<w:name\s+w:val="Title"\s*/>')
_STYLE_ID = re.compile(rb'w:styleId="([^"]+)"')


class MarkItDownConverter:
    """Word, PowerPoint, Excel, HTML, CSV and EPUB to markdown.

    MarkItDown keeps the structure these formats already declare: headings stay
    headings, lists stay lists and tables become pipe tables.
    """

    name = "markitdown"
    formats = frozenset({"docx", "pptx", "xlsx", "html", "htm", "csv", "epub"})

    def convert(self, path: Path) -> str:
        # Imported lazily: MarkItDown pulls in pandas and friends, and tests
        # that never convert an office document should not pay for that.
        from markitdown import MarkItDown

        fmt = path.suffix.lstrip(".").lower()
        options = {}
        if fmt == "docx" and _uses_title_style(path):
            options["style_map"] = _TITLED_DOCX_STYLES
        try:
            result = MarkItDown(enable_plugins=False).convert(str(path), **options)
        except Exception as exc:
            raise IntakeError(f"The file could not be converted: {exc}") from exc
        markdown = result.text_content or ""
        return structure_slides(markdown) if fmt == "pptx" else markdown


def _uses_title_style(path: Path) -> bool:
    """Whether a Word document has a paragraph in the built-in "Title" style.

    The style is looked up by name and then by the id the document gives it,
    because the id is localised ("Titel" in a German Word) and the name is not.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            styles = archive.read("word/styles.xml")
            document = archive.read("word/document.xml")
    except (KeyError, OSError, zipfile.BadZipFile):
        return False
    name = _TITLE_STYLE_NAME.search(styles)
    if name is None:
        return False
    # The name sits inside its <w:style ...> element; the id is on that tag.
    opening = styles.rfind(b"<w:style ", 0, name.start())
    style_id = _STYLE_ID.search(styles, opening, name.start()) if opening >= 0 else None
    return style_id is not None and b'<w:pStyle w:val="' + style_id.group(1) + b'"' in document
