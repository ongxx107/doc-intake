"""Hybrid search over the sample library."""

from __future__ import annotations


def search(library, query: str, **params) -> dict:
    response = library.client.get("/api/search", params={"q": query, **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_keyword_search_finds_an_exact_name_and_marks_it(library):
    result = search(library, "BlueCurrent", mode="keyword")

    top = result["passages"][0]
    assert top["document_id"] == library.documents["html"]["id"]
    assert "<<BlueCurrent>>" in top["highlight"]
    assert top["lexical_rank"] == 1
    assert all(hit["semantic_rank"] is None for hit in result["passages"])
    # Keyword search returns only passages that contain the words.
    assert all("BlueCurrent" in hit["content"] for hit in result["passages"])


def test_a_highlight_covers_the_body_and_only_when_a_word_in_it_matched(library):
    result = search(library, "Fjordline", mode="keyword", limit=50)

    hits = result["passages"]
    # Headings are indexed too, so a passage can match on its breadcrumb alone.
    by_heading = [hit for hit in hits if "fjordline" not in hit["content"].lower()]
    assert by_heading
    assert all(hit["highlight"] is None for hit in by_heading)
    in_body = [hit for hit in hits if hit["highlight"] is not None]
    assert in_body
    assert all("<<Fjordline>>" in hit["highlight"] for hit in in_body)
    assert not any(hit["highlight"].lstrip().startswith("#") for hit in in_body)


def test_keyword_search_matches_word_forms_not_just_exact_strings(library):
    # "certificates expiring" is not in any document; "certificate ... expired" is.
    result = search(library, "certificates expiring", mode="keyword")

    assert result["passages"]
    assert result["passages"][0]["document_id"] in {
        library.documents["txt"]["id"],
        library.documents["md"]["id"],
    }


def test_semantic_search_ranks_by_vector_only(library):
    result = search(library, "biofouling turbidity drift", mode="semantic", limit=5)

    assert len(result["passages"]) == 5
    assert [hit["semantic_rank"] for hit in result["passages"]] == [1, 2, 3, 4, 5]
    assert all(hit["lexical_rank"] is None for hit in result["passages"])
    assert all(hit["highlight"] is None for hit in result["passages"])


def test_hybrid_search_fuses_both_rankings(library):
    result = search(library, "wiper retrofit for Fjordline", limit=10)

    hits = result["passages"]
    scores = [hit["score"] for hit in hits]
    assert scores == sorted(scores, reverse=True)
    # A passage found by both rankings outscores one found by a single ranking.
    both = [hit for hit in hits if hit["semantic_rank"] and hit["lexical_rank"]]
    assert both and hits[0] in both
    k = 60
    top = hits[0]
    assert abs(top["score"] - (1 / (k + top["semantic_rank"]) + 1 / (k + top["lexical_rank"]))) < (
        1e-9
    )
    assert "wiper" in top["content"].lower()


def test_search_can_be_limited_to_one_document(library):
    roadmap = library.documents["pptx"]["id"]

    result = search(library, "Kestrel", document_id=roadmap)

    assert result["passages"]
    assert {hit["document_id"] for hit in result["passages"]} == {roadmap}


def test_search_reports_where_each_passage_sits(library):
    result = search(library, "Iberia grew fastest", mode="keyword")

    top = result["passages"][0]
    assert top["document_title"] == "Q3 2026 Business Review"
    assert top["section"] == "Q3 2026 Business Review > Regional results"


def test_entities_are_found_by_name(library):
    result = search(library, "kestrel")

    names = [entity["name"] for entity in result["entities"]]
    assert names[:2] == ["Kestrel S2", "Kestrel S3"] or names[:2] == ["Kestrel S3", "Kestrel S2"]
    kestrel_s2 = next(entity for entity in result["entities"] if entity["name"] == "Kestrel S2")
    assert kestrel_s2["type"] == "product"
    assert kestrel_s2["documents"] >= 5


def test_search_syntax_and_stray_punctuation_never_cause_an_error(library):
    for query in (
        '"dissolved oxygen" -salmon',
        "what's (the) revenue?? :&|!",
        "100% _underscore_ \\ backslash",
        "or",
        "the",  # only stop words: the keyword side matches nothing
        "🙂",
    ):
        assert isinstance(search(library, query)["passages"], list), query


def test_quoted_phrases_and_exclusions_are_honoured(library):
    with_phrase = search(library, '"dissolved oxygen"', mode="keyword", limit=50)
    without_salmon = search(library, '"dissolved oxygen" -salmon', mode="keyword", limit=50)

    assert with_phrase["passages"]
    assert len(without_salmon["passages"]) < len(with_phrase["passages"])
    assert all("salmon" not in hit["content"].lower() for hit in without_salmon["passages"])


def test_an_empty_query_is_rejected(library):
    assert library.client.get("/api/search", params={"q": ""}).status_code == 422
    assert library.client.get("/api/search", params={"q": "x", "mode": "fuzzy"}).status_code == 422
