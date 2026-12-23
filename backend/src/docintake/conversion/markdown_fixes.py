"""Small repairs applied to every converter's output before it is stored."""

from __future__ import annotations

import re

_EMPTY_ROW = re.compile(r"^\s*\|(?:\s*\|)+\s*$")
_SEPARATOR_ROW = re.compile(r"^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$")
_PIPE_ROW = re.compile(r"^\s*\|.*\|\s*$")


def promote_table_headers(markdown: str) -> str:
    """Give header-less tables their first row as the header.

    Word tables carry no header markup, so converters emit an empty header row
    and push the real one into the body:

        |  |  |            | Region | Revenue |
        | --- | --- |  ->  | --- | --- |
        | Region | Revenue |
    """
    lines = markdown.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if (
            i + 2 < len(lines)
            and _EMPTY_ROW.match(lines[i])
            and _SEPARATOR_ROW.match(lines[i + 1])
            and _PIPE_ROW.match(lines[i + 2])
        ):
            out.append(lines[i + 2])
            out.append(lines[i + 1])
            i += 3
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


_SLIDE_MARK = re.compile(r"^<!-- Slide number: \d+ -->$")
_NOT_SLIDE_TEXT = ("|", "#", "!", "<", "- ", "* ", ">")


def structure_slides(markdown: str) -> str:
    """Give a converted slide deck back the outline it had on screen.

    A deck arrives with every slide title as a top-level heading and every
    bullet as a bare line. Here the first title stays the deck's title, later
    slide titles nest under it, and runs of bare lines become lists again, so
    "Roadmap > Kestrel S3" travels with the bullets on that slide. The slide
    number marker moves below the title it belongs to, so that a chunk which
    starts at the title carries its own slide number and not the next one's.
    """
    out: list[str] = []
    run: list[str] = []
    mark: str | None = None
    titled = False
    in_slide = in_notes = False

    def flush() -> None:
        if len(run) >= 2:
            out.extend(["", *(f"- {line}" for line in run), ""])
        else:
            out.extend(run)
        run.clear()

    def place_mark() -> None:
        nonlocal mark
        if mark is not None:
            out.extend([mark, ""])
            mark = None

    for line in markdown.split("\n"):
        text = line.strip()
        if _SLIDE_MARK.match(text):
            flush()
            place_mark()
            in_slide, in_notes = True, False
            mark = text
        elif text.startswith("### Notes:"):
            flush()
            place_mark()
            in_notes = True
            out.extend([text, ""])
        elif not in_slide or in_notes:
            out.append(line)
        elif text.startswith("# "):
            flush()
            out.extend([text if not titled else "#" + text, ""])
            titled = True
            place_mark()
        elif not text:
            flush()
            out.append(line)
        elif text.startswith(_NOT_SLIDE_TEXT):
            flush()
            place_mark()
            out.append(line)
        else:
            place_mark()
            run.append(text)
    flush()
    place_mark()
    return "\n".join(out)


def normalize_markdown(markdown: str) -> str:
    """Normalise whitespace and strip characters PostgreSQL cannot store."""
    text = markdown.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    # Vertical tabs are PowerPoint's soft line breaks; form feeds are page breaks.
    text = text.replace("\x0b", "\n").replace("\x0c", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return promote_table_headers(text).strip() + "\n"
