"""
Tests for the RAG pipeline: text extraction, chunking, indexing and retrieval.

Embeddings normally come from the configured embeddings API; here a word-count
stand-in replaces it, so the tests run offline and rank chunks by shared words.
"""
import asyncio
import re
import zlib

import numpy as np
import pytest

from app import rag_memory
from app.rag_memory import InMemoryRAG, build_rag_context, chunk_text, extract_text_from_content

DIMENSIONS = 512

CONTRACT_LAW = b"""
Contract Law Basics
A contract is a legally binding agreement between two or more parties.
Essential elements include offer, acceptance, consideration and intention to create legal relations.
When a party fails to perform their contractual obligations, it constitutes a breach of contract.
Remedies for breach include damages, specific performance and rescission.
"""

CRIMINAL_LAW = b"""
Criminal Law Overview
The prosecution must prove guilt beyond reasonable doubt.
The elements of a crime are actus reus, the guilty act, and mens rea, the guilty mind.
Indictable offences such as murder and robbery are tried in the Crown Court.
Summary offences such as minor theft are tried in the magistrates' court.
"""

EVIDENCE_RULES = b"""
Rules of Evidence
Evidence must be relevant and material to be admissible in court.
Hearsay is generally inadmissible unless it falls under an exception.
The best evidence rule requires original documents when available.
"""


def word_count_embedding(text: str) -> np.ndarray:
    """Embed text as hashed word counts: texts that share words score higher."""
    vector = np.zeros(DIMENSIONS)
    for word in re.findall(r"[a-z]+", text.lower()):
        if len(word) > 3:
            vector[zlib.crc32(word.encode()) % DIMENSIONS] += 1.0
    return vector


@pytest.fixture(autouse=True)
def offline_embeddings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the embeddings API with the word-count stand-in."""

    async def fake_generate_embeddings(texts: list[str], *_args: object, **_kwargs: object) -> np.ndarray:
        return np.array([word_count_embedding(text) for text in texts])

    monkeypatch.setattr(rag_memory, "generate_embeddings", fake_generate_embeddings)


def test_plain_text_extraction() -> None:
    text, ok = extract_text_from_content(b"This is a sample legal document about contract law.", "sample.txt")
    assert ok
    assert "contract law" in text


def test_json_extraction() -> None:
    text, ok = extract_text_from_content(b'{"case": "R v Walsh", "verdict": "guilty"}', "case.json")
    assert ok
    assert "R v Walsh" in text


def test_chunking_respects_size_and_covers_text() -> None:
    sample = (CONTRACT_LAW.decode() * 3).strip()
    chunks = chunk_text(sample, chunk_size=200, overlap=30)
    assert len(chunks) > 1
    # A chunk may run up to 100 characters past chunk_size to end on a sentence
    assert all(len(chunk) <= 200 + 100 for chunk in chunks)
    assert "rescission" in " ".join(chunks)


def test_in_memory_rag_retrieves_the_matching_document() -> None:
    rag = InMemoryRAG("http://embeddings.example/v1", "test-key", "embedding")
    documents = [
        {"title": "contract_law.txt", "content": CONTRACT_LAW, "id": "doc1"},
        {"title": "evidence_rules.txt", "content": EVIDENCE_RULES, "id": "doc3"},
    ]

    num_chunks, failed = asyncio.run(rag.index_documents(documents))
    assert num_chunks >= 2
    assert failed == []

    results = asyncio.run(rag.retrieve("What does the best evidence rule require?", top_k=1))
    chunk, score, metadata = results[0]
    assert metadata["document_title"] == "evidence_rules.txt"
    assert "best evidence rule" in chunk
    assert score > 0


@pytest.mark.parametrize(
    ("query", "expected_document"),
    [
        ("What are the essential elements of a contract?", "contract_law.txt"),
        ("Which court tries indictable offences such as murder?", "criminal_law.txt"),
        ("What remedies are available for breach of contract?", "contract_law.txt"),
    ],
)
def test_build_rag_context_uses_the_relevant_document(query: str, expected_document: str) -> None:
    documents = [
        {"title": "contract_law.txt", "content": CONTRACT_LAW, "id": "doc1"},
        {"title": "criminal_law.txt", "content": CRIMINAL_LAW, "id": "doc2"},
    ]

    context, num_chunks, _status = asyncio.run(
        build_rag_context(query, documents, "http://embeddings.example/v1", "test-key", "embedding", top_k=1)
    )

    assert num_chunks == 1
    assert expected_document in context


def test_build_rag_context_without_documents() -> None:
    context, num_chunks, _status = asyncio.run(
        build_rag_context("Anything?", [], "http://embeddings.example/v1", "test-key", "embedding")
    )
    assert (context, num_chunks) == ("", 0)
