"""A scripted stand-in for the language model.

It "reads" a passage by looking for names it knows, which is enough to drive
the whole pipeline deterministically: the same documents always produce the
same graph, and no test makes a network call.
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from collections.abc import Iterator, Sequence
from itertools import pairwise

from docintake.llm import (
    ChunkKnowledge,
    DocumentProfile,
    ExtractedEntity,
    ExtractedRelation,
    LLMError,
    Source,
)

VOCABULARY = {
    "Saltmarsh Instruments": "organization",
    "Fjordline Aquaculture": "organization",
    "Dunmore Port Authority": "organization",
    "BlueCurrent Systems": "organization",
    "Kestrel S2": "product",
    "Kestrel S3": "product",
    "Harbor": "product",
    "Priya Nair": "person",
    "Daniel Okafor": "person",
    "Ingrid Solheim": "person",
    "MQTT broker": "technology",
    "LoRaWAN": "technology",
    "biofouling": "concept",
}

ANSWER_TOKENS = ["The library says ", "so ", "[1]."]


class FakeLLM:
    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.questions: list[str] = []
        self.sources: list[list[Source]] = []
        self.facts: list[list[str]] = []
        # Passages containing this text fail extraction, as a refusal would.
        self.fail_extraction_on: str | None = None
        self.fail_profile = False
        self.fail_answer = False
        self._lock = threading.Lock()

    def profile(self, *, filename: str, markdown: str) -> DocumentProfile:
        self._count("profile")
        if self.fail_profile:
            raise LLMError("The model is unavailable.")
        heading = re.search(r"^#\s+(.+)$", markdown, re.MULTILINE)
        title = heading.group(1).strip() if heading else f"Notes from {filename}"
        return DocumentProfile(
            title=title, summary=f"A document about {title}.", doc_type="test document"
        )

    def extract(self, *, title: str, section: str, passage: str) -> ChunkKnowledge:
        self._count("extract")
        if self.fail_extraction_on and self.fail_extraction_on in passage:
            raise LLMError("The model declined to process this passage.")
        lowered = passage.lower()
        found = sorted(
            (name for name in VOCABULARY if name.lower() in lowered),
            key=lambda name: lowered.index(name.lower()),
        )
        return ChunkKnowledge(
            entities=[
                ExtractedEntity(
                    name=name,
                    type=VOCABULARY[name],
                    description=f"{name}, as described in {title}.",
                )
                for name in found
            ],
            relations=[
                ExtractedRelation(
                    source=first,
                    target=second,
                    predicate="appears with",
                    evidence=passage[:80],
                )
                for first, second in pairwise(found)
            ],
        )

    def answer(
        self, *, question: str, sources: Sequence[Source], facts: Sequence[str]
    ) -> Iterator[str]:
        self._count("answer")
        self.questions.append(question)
        self.sources.append(list(sources))
        self.facts.append(list(facts))
        yield ANSWER_TOKENS[0]
        if self.fail_answer:
            raise LLMError("The Anthropic API could not be reached.")
        yield from ANSWER_TOKENS[1:]

    def _count(self, call: str) -> None:
        # `extract` runs on several threads at once.
        with self._lock:
            self.calls[call] += 1
