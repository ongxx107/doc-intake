"""The knowledge graph views behind the map, over the sample library."""

from __future__ import annotations

import uuid


def graph(library, **params) -> dict:
    response = library.client.get("/api/graph", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def node_by_label(view: dict, label: str) -> dict:
    return next(node for node in view["nodes"] if node["label"] == label)


def assert_well_formed(view: dict) -> None:
    ids = [node["id"] for node in view["nodes"]]
    assert len(ids) == len(set(ids)), "duplicate nodes"
    edge_ids = [edge["id"] for edge in view["edges"]]
    assert len(edge_ids) == len(set(edge_ids)), "duplicate edges"
    # A renderer cannot draw an edge to a node it was never given.
    for edge in view["edges"]:
        assert edge["source"] in ids and edge["target"] in ids, edge


def test_the_overview_shows_every_document_and_the_entities_that_connect_them(library):
    view = graph(library)

    assert_well_formed(view)
    documents = [node for node in view["nodes"] if node["kind"] == "document"]
    entities = [node for node in view["nodes"] if node["kind"] == "entity"]
    assert len(documents) == 7
    assert {node["label"] for node in documents} >= {
        "Q3 2026 Business Review",
        "Kestrel S2 Water Quality Buoy",
        "Harbor Platform Architecture",
    }
    assert all(node["weight"] >= 1 for node in documents)  # chunk counts

    kestrel = node_by_label(view, "Kestrel S2")
    assert kestrel["type"] == "product"
    assert kestrel["documents"] == 6  # every sample but the sales pipeline
    # Entities come ordered by how many documents they tie together.
    assert entities[0]["documents"] == max(node["documents"] for node in entities)

    kinds = {edge["kind"] for edge in view["edges"]}
    assert {"mentions", "relation"} <= kinds
    mentions = [edge for edge in view["edges"] if edge["target"] == kestrel["id"]]
    assert len([edge for edge in mentions if edge["kind"] == "mentions"]) == 6


def test_the_overview_can_be_capped(library):
    view = graph(library, entity_limit=3)

    assert_well_formed(view)
    assert len([node for node in view["nodes"] if node["kind"] == "entity"]) == 3
    assert len([node for node in view["nodes"] if node["kind"] == "document"]) == 7

    documents_only = graph(library, entity_limit=0)
    assert_well_formed(documents_only)
    assert all(node["kind"] == "document" for node in documents_only["nodes"])


def test_focusing_a_document_shows_what_it_mentions_and_where_that_leads(library):
    interview = library.documents["html"]

    view = graph(library, focus=f"doc:{interview['id']}")

    assert_well_formed(view)
    labels = {node["label"] for node in view["nodes"]}
    assert "Customer interview: Fjordline Aquaculture" in labels
    # Its own entities...
    assert {"Fjordline Aquaculture", "BlueCurrent Systems", "Daniel Okafor"} <= labels
    # ...and other documents reached through them.
    assert {"Q3 2026 Business Review", "Product Roadmap 2027"} <= labels
    # Entities this document does not mention are not pulled in.
    assert "Ingrid Solheim" not in labels


def test_focusing_an_entity_shows_its_documents_and_related_entities(library):
    overview = graph(library)
    competitor = node_by_label(overview, "BlueCurrent Systems")

    view = graph(library, focus=competitor["id"])

    assert_well_formed(view)
    documents = [node["label"] for node in view["nodes"] if node["kind"] == "document"]
    assert documents == ["Customer interview: Fjordline Aquaculture"]
    entities = {node["label"] for node in view["nodes"] if node["kind"] == "entity"}
    assert "BlueCurrent Systems" in entities and len(entities) >= 2
    relations = [edge for edge in view["edges"] if edge["kind"] == "relation"]
    assert relations and all(edge["label"] == "appears with" for edge in relations)


def test_an_unknown_or_malformed_focus_is_handled(library):
    missing = graph(library, focus=f"doc:{uuid.uuid4()}")
    assert missing == {"nodes": [], "edges": []}

    for bad in ("chunk:123", "doc:not-a-uuid", "nonsense"):
        response = library.client.get("/api/graph", params={"focus": bad})
        assert response.status_code == 422, bad


def test_an_entity_page_gathers_everything_known_about_it(library):
    overview = graph(library)
    person = node_by_label(overview, "Priya Nair")

    response = library.client.get(f"/api/entities/{person['id'].removeprefix('ent:')}")

    assert response.status_code == 200
    detail = response.json()
    assert (detail["name"], detail["type"]) == ("Priya Nair", "person")
    assert detail["description"].startswith("Priya Nair, as described in")
    titles = {document["title"] for document in detail["documents"]}
    assert {"Harbor Platform Architecture", "Product Roadmap 2027"} <= titles
    assert detail["relations"]
    for relation in detail["relations"]:
        assert relation["predicate"] == "appears with"
        assert relation["evidence"] and relation["other"]["name"] != "Priya Nair"
        assert relation["document"]["title"] in titles
    assert detail["passages"] and all("Priya Nair" in p["content"] for p in detail["passages"])

    assert library.client.get(f"/api/entities/{uuid.uuid4()}").status_code == 404


def test_a_document_page_lists_its_entities_and_nearest_documents(library):
    review = library.documents["docx"]

    detail = library.client.get(f"/api/documents/{review['id']}").json()

    assert detail["top_entities"][0]["mentions"] >= detail["top_entities"][-1]["mentions"]
    similar = detail["similar"]
    assert 1 <= len(similar) <= 5
    assert review["id"] not in {item["id"] for item in similar}
    similarities = [item["similarity"] for item in similar]
    assert similarities == sorted(similarities, reverse=True)
