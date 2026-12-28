"""Automated tests for STEP 5 text chunking (text_splitter.py)."""

import json
import sys
from pathlib import Path

from langchain_core.documents import Document

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.rag.text_splitter import (
    DEFAULT_CHUNKS_FILE,
    SOURCE_URLS,
    build_knowledge_base_chunks,
    split_documents,
)

REQUIRED_CHUNK_KEYS = {
    "chunk_id",
    "content",
    "source",
    "source_url",
    "page_number",
    "character_count",
}


def test_split_documents_empty_and_whitespace_skipped():
    docs = [
        Document(page_content="   \n\t  ", metadata={"source": "rbi_beware.pdf", "page": 0, "page_number": 1}),
        Document(page_content="", metadata={"source": "rbi_beware.pdf", "page": 1, "page_number": 2}),
    ]
    chunks = split_documents(docs)
    assert chunks == []


def test_split_documents_preserves_metadata_and_deterministic_ids():
    long_text = ("Phishing alert: verify your bank account never share OTP. " * 45).strip()
    docs = [
        Document(
            page_content=long_text,
            metadata={
                "source": "rbi_beware.pdf",
                "page": 4,
                "page_number": 5,
                "custom_flag": "keep_me",
            },
        )
    ]

    chunks_run_1 = split_documents(docs, chunk_size=1000, chunk_overlap=200)
    chunks_run_2 = split_documents(docs, chunk_size=1000, chunk_overlap=200)

    assert len(chunks_run_1) >= 2
    assert [c.metadata["chunk_id"] for c in chunks_run_1] == [
        c.metadata["chunk_id"] for c in chunks_run_2
    ]

    ids = [c.metadata["chunk_id"] for c in chunks_run_1]
    assert len(ids) == len(set(ids)), "Chunk IDs must be unique."

    for chunk in chunks_run_1:
        assert chunk.page_content.strip()
        assert len(chunk.page_content) <= 1000
        assert chunk.metadata["source"] == "rbi_beware.pdf"
        assert chunk.metadata["source_url"] == SOURCE_URLS["rbi_beware.pdf"]
        assert chunk.metadata["page_number"] == 5
        assert chunk.metadata["custom_flag"] == "keep_me"
        assert chunk.metadata["character_count"] == len(chunk.page_content)


def test_split_documents_saves_json_with_required_schema(tmp_path):
    output_file = tmp_path / "chunks.json"
    docs = [
        Document(
            page_content="Never click suspicious SMS links claiming urgent KYC expiry.",
            metadata={"source": "cert_in_digital_safety.pdf", "page": 0, "page_number": 1},
        )
    ]

    chunks = split_documents(docs, save_json=True, output_path=output_file)
    assert len(chunks) == 1
    assert output_file.is_file()

    data = json.loads(output_file.read_text(encoding="utf-8"))
    assert isinstance(data, list) and len(data) == 1
    assert set(data[0].keys()) == REQUIRED_CHUNK_KEYS
    assert data[0]["source"] == "cert_in_digital_safety.pdf"
    assert data[0]["source_url"] == SOURCE_URLS["cert_in_digital_safety.pdf"]
    assert data[0]["page_number"] == 1
    assert data[0]["character_count"] == len(data[0]["content"])


def test_build_knowledge_base_chunks_real_documents():
    chunks = build_knowledge_base_chunks(output_path=DEFAULT_CHUNKS_FILE)
    assert len(chunks) > 0
    assert DEFAULT_CHUNKS_FILE.is_file()

    data = json.loads(DEFAULT_CHUNKS_FILE.read_text(encoding="utf-8"))
    assert len(data) == len(chunks)

    ids = set()
    sources = set()
    for item in data:
        assert set(item.keys()) == REQUIRED_CHUNK_KEYS
        assert item["content"].strip()
        assert item["chunk_id"] not in ids
        ids.add(item["chunk_id"])
        assert item["character_count"] == len(item["content"])
        assert item["character_count"] <= 1000
        assert isinstance(item["page_number"], int) and item["page_number"] >= 1
        assert item["source_url"], f"Missing source_url for {item['source']}"
        sources.add(item["source"])

    assert sources == set(SOURCE_URLS.keys())


def test_token_aware_splitting_respects_max_tokens_and_preserves_content():
    from app.services.rag.text_splitter import DEFAULT_MAX_TOKENS, load_tokenizer

    tokenizer = load_tokenizer()
    # Build text with >256 tokens (short punctuation/URL-like tokens trigger MiniLM overflow)
    dense_text = " ".join(f"https://bank-{i}.example.org/kyc?otp={i}" for i in range(40))
    docs = [
        Document(
            page_content=dense_text,
            metadata={"source": "cert_in_digital_safety.pdf", "page": 17, "page_number": 18},
        )
    ]

    full_token_len = len(tokenizer(dense_text, add_special_tokens=True, truncation=False)["input_ids"])
    assert full_token_len > 256

    chunks = split_documents(docs, max_tokens=DEFAULT_MAX_TOKENS, token_overlap=40)
    assert len(chunks) >= 2
    for chunk in chunks:
        tok_len = len(tokenizer(chunk.page_content, add_special_tokens=True, truncation=False)["input_ids"])
        assert tok_len <= DEFAULT_MAX_TOKENS, f"Chunk exceeds {DEFAULT_MAX_TOKENS} tokens: {tok_len}"
        assert chunk.metadata["source"] == "cert_in_digital_safety.pdf"
        assert chunk.metadata["page_number"] == 18

    # Every marker in the original text must appear in at least one chunk
    combined = "\n".join(c.page_content for c in chunks)
    for i in range(40):
        assert f"https://bank-{i}.example.org/kyc?otp={i}" in combined


def test_knowledge_base_chunks_all_fit_within_model_max_tokens():
    from app.services.rag.text_splitter import DEFAULT_MAX_TOKENS, load_tokenizer

    tokenizer = load_tokenizer()
    data = json.loads(DEFAULT_CHUNKS_FILE.read_text(encoding="utf-8"))
    for item in data:
        tok_len = len(tokenizer(item["content"], add_special_tokens=True, truncation=False)["input_ids"])
        assert tok_len <= DEFAULT_MAX_TOKENS, (
            f"Chunk {item['chunk_id']} has {tok_len} tokens (> {DEFAULT_MAX_TOKENS})"
        )
        assert tok_len <= 256
