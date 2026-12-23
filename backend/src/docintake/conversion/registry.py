"""The capability table: which formats can be read, and by what.

Routing is a lookup against this table, never a judgment call for a model. The
table is built from the converters actually installed, so the router, the
refusal message and the public formats endpoint cannot drift apart.
"""

from __future__ import annotations

import codecs
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from docintake.conversion.base import Converter, IntakeError
from docintake.conversion.office import MarkItDownConverter
from docintake.conversion.pdf import PdfLayoutConverter

Route = Literal["native", "convert", "unsupported"]

# Already text: read directly, no conversion.
NATIVE_TEXT = frozenset({"md", "markdown", "txt"})

_ZIP_CONTAINERS = frozenset({"docx", "pptx", "xlsx", "epub"})
_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")
_UTF16_MARKS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)


@dataclass(frozen=True)
class Capability:
    format: str
    route: Route
    converter: str | None


class ConverterRegistry:
    def __init__(self, converters: Sequence[Converter]) -> None:
        self._by_format: dict[str, Converter] = {}
        for converter in converters:
            for fmt in converter.formats:
                # Earlier converters win, so order expresses preference.
                self._by_format.setdefault(fmt, converter)

    def route_for(self, fmt: str) -> tuple[Route, Converter | None]:
        if fmt in NATIVE_TEXT:
            return "native", None
        converter = self._by_format.get(fmt)
        if converter is not None:
            return "convert", converter
        return "unsupported", None

    def converter(self, name: str) -> Converter:
        for converter in self._by_format.values():
            if converter.name == name:
                return converter
        raise KeyError(name)

    def capabilities(self) -> list[Capability]:
        native = [Capability(fmt, "native", None) for fmt in sorted(NATIVE_TEXT)]
        converted = [
            Capability(fmt, "convert", converter.name)
            for fmt, converter in sorted(self._by_format.items())
        ]
        return native + converted

    def supported_formats(self) -> list[str]:
        return sorted(NATIVE_TEXT | self._by_format.keys())


def default_registry() -> ConverterRegistry:
    return ConverterRegistry([PdfLayoutConverter(), MarkItDownConverter()])


def format_of(filename: str) -> str:
    """The format a filename claims, from its extension."""
    return Path(filename).suffix.lstrip(".").lower()


def verify_signature(fmt: str, path: Path) -> None:
    """Reject a file whose content contradicts its extension.

    A renamed binary would otherwise reach a converter and fail with an error
    nobody can act on.
    """
    with path.open("rb") as handle:
        head = handle.read(4096)
    if not head:
        raise IntakeError("The file is empty.")
    if fmt == "pdf":
        if b"%PDF-" not in head[:1024]:
            raise IntakeError("The file has a .pdf extension but is not a PDF.")
    elif fmt in _ZIP_CONTAINERS:
        if not head.startswith(_ZIP_MAGIC):
            raise IntakeError(
                f"The file has a .{fmt} extension but is not a valid {fmt} document. "
                "Legacy binary Office files need saving in the current format first."
            )
    elif b"\x00" in head and not head.startswith(_UTF16_MARKS):
        raise IntakeError(f"The file has a .{fmt} extension but contains binary data.")


def read_text_file(path: Path) -> str:
    """Read a text file, tolerating the encodings Windows tools still produce."""
    data = path.read_bytes()
    # UTF-16 is only trusted when a byte-order mark announces it: almost any
    # byte sequence decodes as UTF-16 without error, into nonsense.
    if data.startswith(_UTF16_MARKS):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")
