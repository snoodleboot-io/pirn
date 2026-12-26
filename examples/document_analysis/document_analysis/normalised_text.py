"""``NormalisedText`` for the document analysis example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class NormalisedText:
    title: str
    body: str
    words: list[str]
    sentences: list[str]
    word_count: int
    sentence_count: int
