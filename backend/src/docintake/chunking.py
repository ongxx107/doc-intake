"""Markdown-aware chunking.

Splitting on a fixed character count cuts tables in half and separates a
passage from the heading that says what it is about. This chunker works on
markdown blocks instead:

* a chunk starts at a heading where it can, and records the heading breadcrumb
  it sits under, so "Q3 Summary > Regional results" travels with the text
* a table is never split mid-row; one too large for a chunk is split between
  rows, and every piece repeats the header
* small neighbouring sections are packed together rather than left as slivers
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_TABLE_ROW = re.compile(r"^\s*\|")
_TABLE_SEPARATOR = re.compile(r"^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_INLINE_MARKUP = re.compile(r"[*_`]+")


@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    section: str
    content: str


@dataclass(frozen=True)
class _Block:
    kind: str  # "heading" | "table" | "code" | "text"
    text: str
    path: tuple[str, ...]


def chunk_markdown(
    markdown: str, *, target_chars: int = 1500, max_chars: int = 2200
) -> list[ChunkDraft]:
    """Split a markdown document into retrieval-sized chunks."""
    min_chars = target_chars // 4
    chunks: list[tuple[tuple[str, ...], str]] = []
    buffer: list[_Block] = []

    def size() -> int:
        return sum(len(block.text) + 2 for block in buffer)

    def has_body() -> bool:
        return any(block.kind != "heading" for block in buffer)

    def flush(*, carry_headings: bool = False) -> None:
        carried: list[_Block] = []
        if carry_headings:
            # A heading is never left at the foot of a chunk, cut off from its text.
            while buffer and buffer[-1].kind == "heading":
                carried.insert(0, buffer.pop())
        if buffer:
            # The breadcrumb is where the chunk's text sits. A title that merely
            # opens the chunk does not pull the breadcrumb up to its own level.
            body = [block.path for block in buffer if block.kind != "heading"]
            paths = body or [block.path for block in buffer]
            chunks.append((_common_prefix(paths), "\n\n".join(block.text for block in buffer)))
            buffer.clear()
        buffer.extend(carried)

    for block in _blocks(markdown):
        if block.kind == "heading":
            # A heading opens a new chunk, unless what came before is too small
            # to stand on its own.
            if has_body() and size() >= min_chars:
                flush()
            buffer.append(block)
            continue
        for piece in _fit(block, max_chars, target_chars):
            if has_body() and size() + len(piece.text) > target_chars:
                flush(carry_headings=True)
            buffer.append(piece)
    flush()

    return [
        ChunkDraft(ordinal=i, section=" > ".join(path), content=content)
        for i, (path, content) in enumerate(chunks)
        if content.strip()
    ]


def _common_prefix(paths: list[tuple[str, ...]]) -> tuple[str, ...]:
    """The heading breadcrumb shared by every block of a chunk."""
    prefix = paths[0]
    for path in paths[1:]:
        shared = 0
        while shared < min(len(prefix), len(path)) and prefix[shared] == path[shared]:
            shared += 1
        prefix = prefix[:shared]
    return prefix


def _blocks(markdown: str) -> list[_Block]:
    """Parse markdown into headings, tables, code fences and text blocks."""
    blocks: list[_Block] = []
    path: list[tuple[int, str]] = []
    pending: list[str] = []
    pending_kind = "text"

    def emit() -> None:
        nonlocal pending_kind
        if pending:
            text = "\n".join(pending).strip("\n")
            if text.strip():
                blocks.append(_Block(pending_kind, text, tuple(title for _, title in path)))
            pending.clear()
        pending_kind = "text"

    fence: str | None = None
    for line in markdown.split("\n"):
        if fence is not None:
            pending.append(line)
            if line.strip().startswith(fence):
                fence = None
                emit()
            continue

        opening = _FENCE.match(line)
        if opening:
            emit()
            fence = opening.group(1)
            pending_kind = "code"
            pending.append(line)
            continue

        heading = _HEADING.match(line)
        if heading:
            emit()
            level = len(heading.group(1))
            title = _INLINE_MARKUP.sub("", heading.group(2)).strip()
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, title))
            blocks.append(_Block("heading", line.strip(), tuple(t for _, t in path)))
            continue

        if not line.strip():
            emit()
            continue

        kind = "table" if _TABLE_ROW.match(line) else "text"
        if pending and kind != pending_kind:
            emit()
        pending_kind = kind
        pending.append(line)
    emit()
    return blocks


def _fit(block: _Block, max_chars: int, target_chars: int) -> list[_Block]:
    """Return the block unchanged if it fits in a chunk, else split it sensibly."""
    if len(block.text) <= max_chars:
        return [block]
    if block.kind == "table":
        pieces = _split_table(block.text, target_chars)
    elif block.kind == "code" or "\n" in block.text:
        pieces = _pack(block.text.split("\n"), "\n", target_chars)
    else:
        pieces = _pack(_SENTENCE_BREAK.split(block.text), " ", target_chars)
    return [_Block(block.kind, piece, block.path) for piece in pieces]


def _split_table(table: str, target_chars: int) -> list[str]:
    """Split a table between rows, repeating the header in every piece."""
    lines = table.split("\n")
    if len(lines) >= 2 and _TABLE_SEPARATOR.match(lines[1]):
        header, rows = lines[:2], lines[2:]
    else:
        header, rows = [], lines
    header_text = "\n".join(header)
    budget = max(target_chars - len(header_text), target_chars // 2)
    return [f"{header_text}\n{body}" if header else body for body in _pack(rows, "\n", budget)]


def _pack(parts: list[str], joiner: str, target_chars: int) -> list[str]:
    """Greedily pack parts into pieces of about `target_chars`."""
    pieces: list[str] = []
    current: list[str] = []
    length = 0
    for part in parts:
        for fragment in _hard_split(part, target_chars):
            if current and length + len(fragment) > target_chars:
                pieces.append(joiner.join(current))
                current, length = [], 0
            current.append(fragment)
            length += len(fragment) + len(joiner)
    if current:
        pieces.append(joiner.join(current))
    return pieces


def _hard_split(text: str, limit: int) -> list[str]:
    """Last resort for a single unbroken run longer than a chunk: cut at spaces."""
    if len(text) <= limit:
        return [text]
    pieces: list[str] = []
    while len(text) > limit:
        cut = text.rfind(" ", 0, limit)
        cut = cut if cut > limit // 2 else limit
        pieces.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        pieces.append(text)
    return pieces


def embedding_text(section: str, content: str) -> str:
    """The text that gets embedded: the chunk with its heading breadcrumb in front.

    A chunk from the middle of a section rarely repeats what the section is
    about; putting the breadcrumb in front gives the vector that context.
    """
    return f"{section}\n\n{content}" if section else content
