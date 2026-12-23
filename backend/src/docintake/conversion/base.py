"""Contracts shared by every converter."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class IntakeError(Exception):
    """An expected ingestion failure with a message meant for the person who uploaded the file.

    Raised for things like a scanned PDF with no text layer or a file whose
    content does not match its extension. Anything else is a bug and surfaces
    as an unexpected error.
    """


class Converter(Protocol):
    """Turns one family of file formats into markdown."""

    name: str
    formats: frozenset[str]

    def convert(self, path: Path) -> str:
        """Return the document as markdown. Raise IntakeError if it cannot be read."""
        ...
