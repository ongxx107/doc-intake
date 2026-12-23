"""Turning incoming files into markdown."""

from docintake.conversion.base import Converter, IntakeError
from docintake.conversion.markdown_fixes import normalize_markdown
from docintake.conversion.registry import (
    NATIVE_TEXT,
    Capability,
    ConverterRegistry,
    default_registry,
    format_of,
    read_text_file,
    verify_signature,
)

__all__ = [
    "NATIVE_TEXT",
    "Capability",
    "Converter",
    "ConverterRegistry",
    "IntakeError",
    "default_registry",
    "format_of",
    "normalize_markdown",
    "read_text_file",
    "verify_signature",
]
