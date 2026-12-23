from docintake.chunking import chunk_markdown, embedding_text

PARAGRAPH = "The buoy reports a reading every five minutes over the radio link. " * 6


def table(rows: int) -> str:
    lines = ["| Region | Revenue | Growth |", "| --- | --- | --- |"]
    lines += [f"| Region number {i} | {1000 + i} | {i}.5% |" for i in range(rows)]
    return "\n".join(lines)


def test_a_chunk_starts_at_a_heading_and_records_where_it_sits():
    markdown = (
        f"# Review\n\n{PARAGRAPH}\n\n## Results\n\n{PARAGRAPH}\n\n### Nordics\n\n{PARAGRAPH}\n"
    )

    chunks = chunk_markdown(markdown, target_chars=500, max_chars=800)

    assert [chunk.section for chunk in chunks] == [
        "Review",
        "Review > Results",
        "Review > Results > Nordics",
    ]
    assert chunks[1].content.startswith("## Results")
    assert [chunk.ordinal for chunk in chunks] == [0, 1, 2]


def test_a_sibling_heading_replaces_the_one_before_it_in_the_breadcrumb():
    markdown = f"# Doc\n\n## First\n\n{PARAGRAPH}\n\n## Second\n\n{PARAGRAPH}\n"

    chunks = chunk_markdown(markdown, target_chars=400, max_chars=800)

    assert [chunk.section for chunk in chunks] == ["Doc > First", "Doc > Second"]


def test_a_heading_is_never_left_at_the_foot_of_a_chunk():
    markdown = f"# Doc\n\n{PARAGRAPH}\n\n## Details\n\n{PARAGRAPH * 4}\n"

    # The first paragraph is too small to end a chunk at the heading, and too
    # large to share one with the section that follows.
    chunks = chunk_markdown(markdown, target_chars=1800, max_chars=2200)

    assert len(chunks) == 2
    assert not chunks[0].content.rstrip().endswith("## Details")
    assert chunks[1].content.startswith("## Details")
    assert chunks[1].section == "Doc > Details"


def test_sections_with_nothing_in_common_share_no_breadcrumb():
    chunks = chunk_markdown("# One\n\nShort.\n\n# Two\n\nAlso short.\n")

    assert [chunk.section for chunk in chunks] == [""]


def test_small_sections_are_packed_into_one_chunk():
    markdown = "# Notes\n\n## One\n\nShort.\n\n## Two\n\nAlso short.\n\n## Three\n\nBrief.\n"

    chunks = chunk_markdown(markdown, target_chars=1500, max_chars=2200)

    assert len(chunks) == 1
    # The breadcrumb is what the packed sections have in common.
    assert chunks[0].section == "Notes"
    assert "Also short." in chunks[0].content


def test_a_large_table_is_split_between_rows_and_every_piece_keeps_the_header():
    markdown = f"# Data\n\n{table(60)}\n"

    chunks = chunk_markdown(markdown, target_chars=600, max_chars=900)

    assert len(chunks) > 2
    pieces = [chunk.content.replace("# Data\n\n", "") for chunk in chunks]
    for piece in pieces:
        lines = piece.split("\n")
        assert lines[0] == "| Region | Revenue | Growth |"
        assert lines[1] == "| --- | --- | --- |"
        # Whole rows only.
        assert all(line.startswith("|") and line.endswith("|") for line in lines)
    rows = [line for piece in pieces for line in piece.split("\n")[2:]]
    assert rows == [f"| Region number {i} | {1000 + i} | {i}.5% |" for i in range(60)]


def test_a_table_that_fits_is_never_split():
    markdown = f"# Data\n\n{PARAGRAPH}\n\n{table(8)}\n"

    chunks = chunk_markdown(markdown, target_chars=500, max_chars=900)

    assert sum(table(8) in chunk.content for chunk in chunks) == 1


def test_a_heading_inside_a_code_fence_is_not_a_heading():
    markdown = "# Guide\n\n```bash\n# install the thing\nmake install\n```\n\nDone.\n"

    chunks = chunk_markdown(markdown)

    assert len(chunks) == 1
    assert chunks[0].section == "Guide"
    assert "# install the thing" in chunks[0].content


def test_a_long_paragraph_is_split_at_sentence_ends():
    sentences = [f"Sentence number {i} says something of moderate length." for i in range(80)]

    chunks = chunk_markdown(" ".join(sentences), target_chars=600, max_chars=900)

    assert len(chunks) > 3
    assert all(len(chunk.content) <= 900 for chunk in chunks)
    assert all(chunk.content.endswith(".") for chunk in chunks)
    assert " ".join(chunk.content for chunk in chunks) == " ".join(sentences)


def test_text_with_no_break_anywhere_is_still_cut_to_size():
    chunks = chunk_markdown("x" * 5000, target_chars=600, max_chars=900)

    assert all(len(chunk.content) <= 900 for chunk in chunks)
    assert sum(len(chunk.content) for chunk in chunks) == 5000


def test_text_without_headings_has_an_empty_section():
    chunks = chunk_markdown("Just a note.\n\nAnd another line.")

    assert [chunk.section for chunk in chunks] == [""]


def test_empty_input_gives_no_chunks():
    assert chunk_markdown("") == []
    assert chunk_markdown("\n\n   \n") == []


def test_heading_markup_is_dropped_from_the_breadcrumb():
    chunks = chunk_markdown("# **Bold** title `code`\n\nBody text.\n")

    assert chunks[0].section == "Bold title code"


def test_the_breadcrumb_is_embedded_with_the_chunk():
    assert embedding_text("Review > Results", "Up 8.9%.") == "Review > Results\n\nUp 8.9%."
    assert embedding_text("", "Up 8.9%.") == "Up 8.9%."
