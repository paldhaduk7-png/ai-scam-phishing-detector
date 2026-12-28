"""
Text Splitter for ScamShield's Cybersecurity Knowledge Base.

Splits LangChain Document objects produced by `document_loader.load_pdf_documents`
into overlapping chunks using LangChain's RecursiveCharacterTextSplitter, preserving
source metadata for future RAG citations and saving chunks to JSON.
"""

from collections import Counter
import hashlib
import json
import logging
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from transformers import AutoTokenizer

from app.services.rag.document_loader import load_pdf_documents

logger = logging.getLogger("scamshield.rag.text_splitter")

# Resolve default paths relative to backend/
_BACKEND_DIR = Path(__file__).resolve().parents[3]
DEFAULT_CHUNKS_DIR = _BACKEND_DIR / "knowledge_base" / "chunks"
DEFAULT_CHUNKS_FILE = DEFAULT_CHUNKS_DIR / "chunks.json"

# Default splitter configuration
DEFAULT_CHUNK_SIZE = 1000
DEFAULT_CHUNK_OVERLAP = 200
DEFAULT_SEPARATORS = ["\n\n", "\n", " ", ""]

# Token-aware secondary splitting configuration (aligned with MiniLM max_seq_length=256)
TOKENIZER_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_MAX_TOKENS = 240
DEFAULT_TOKEN_OVERLAP = 40

_tokenizer_lock = threading.Lock()
_cached_tokenizer: Optional[Any] = None
_cached_tokenizer_name: Optional[str] = None

# Known official source URLs for citation metadata (mirrors knowledge_base/README.md)
SOURCE_URLS: Dict[str, str] = {
    "cert_in_digital_safety.pdf": "https://www.cert-in.org.in/PDF/CSH_Booklet25.pdf",
    "ai_phishing_guide.pdf": "https://cert-in.org.in/PDF/AI_booklet.pdf",
    "rbi_beware.pdf": "https://www.rbi.org.in/commonman/Upload/english/Content/PDFs/English%20BEAWARE.pdf",
}


def _generate_chunk_id(source: str, page_number: Optional[int], chunk_index: int, content: str) -> str:
    """Generates a deterministic, unique chunk identifier."""
    stem = Path(source).stem.replace(" ", "_").lower()
    page_part = f"p{page_number:03d}" if isinstance(page_number, int) else "p000"
    digest = hashlib.sha256(
        f"{source}|{page_number}|{chunk_index}|{content}".encode("utf-8")
    ).hexdigest()[:8]
    return f"{stem}_{page_part}_c{chunk_index:03d}_{digest}"


def _serialize_chunk(doc: Document) -> Dict[str, Any]:
    """Formats a chunk Document into the persisted JSON schema."""
    metadata = doc.metadata or {}
    content = doc.page_content
    return {
        "chunk_id": metadata["chunk_id"],
        "content": content,
        "source": metadata.get("source", "unknown"),
        "source_url": metadata.get("source_url"),
        "page_number": metadata.get("page_number"),
        "character_count": len(content),
    }


def save_chunks_to_json(
    chunks: List[Document],
    output_path: Optional[Path | str] = None,
) -> Path:
    """Saves chunk Documents to a JSON file containing required citation fields."""
    dest = Path(output_path) if output_path is not None else DEFAULT_CHUNKS_FILE
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = [_serialize_chunk(chunk) for chunk in chunks]
    dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Saved %d chunk(s) to: %s", len(payload), dest)
    return dest


def load_tokenizer(model_name: str = TOKENIZER_MODEL_NAME) -> Any:
    """Loads and caches the Hugging Face fast tokenizer once per process."""
    global _cached_tokenizer, _cached_tokenizer_name

    if _cached_tokenizer is not None and _cached_tokenizer_name == model_name:
        return _cached_tokenizer

    with _tokenizer_lock:
        if _cached_tokenizer is not None and _cached_tokenizer_name == model_name:
            return _cached_tokenizer

        try:
            tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=True)
        except OSError:
            tokenizer = AutoTokenizer.from_pretrained(model_name)

        _cached_tokenizer = tokenizer
        _cached_tokenizer_name = model_name
        return _cached_tokenizer


def split_oversized_text_by_tokens(
    text: str,
    tokenizer: Any,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    token_overlap: int = DEFAULT_TOKEN_OVERLAP,
) -> List[str]:
    """
    Splits a text into token-bounded slices only if it exceeds `max_tokens`
    (including special tokens such as [CLS]/[SEP]).

    Uses character offset mappings so the original casing, punctuation, and
    every character of content are preserved verbatim without decoding artifacts.
    """
    if not text or not text.strip():
        return []

    full_ids = tokenizer(text, add_special_tokens=True, truncation=False)["input_ids"]
    if len(full_ids) <= max_tokens:
        return [text]

    special_count = tokenizer.num_special_tokens_to_add(pair=False)
    content_max = max(1, max_tokens - special_count)
    step = max(1, content_max - token_overlap)

    encoded = tokenizer(
        text,
        add_special_tokens=False,
        truncation=False,
        return_offsets_mapping=True,
    )
    offsets = encoded["offset_mapping"]
    total_tokens = len(offsets)

    slices: List[str] = []
    start_tok = 0
    while start_tok < total_tokens:
        end_tok = min(start_tok + content_max, total_tokens)
        char_start = 0 if start_tok == 0 else offsets[start_tok][0]
        char_end = len(text) if end_tok == total_tokens else offsets[end_tok - 1][1]

        piece = text[char_start:char_end].strip()
        if piece:
            slices.append(piece)

        if end_tok == total_tokens:
            break
        start_tok += step

    return slices


def split_documents(
    documents: List[Document],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    separators: Optional[List[str]] = None,
    max_tokens: Optional[int] = DEFAULT_MAX_TOKENS,
    token_overlap: int = DEFAULT_TOKEN_OVERLAP,
    tokenizer_model_name: str = TOKENIZER_MODEL_NAME,
    save_json: bool = False,
    output_path: Optional[Path | str] = None,
) -> List[Document]:
    """
    Splits LangChain Document objects into smaller overlapping chunks.

    Applies character-based recursive splitting first, then token-aware splitting
    for any chunk exceeding `max_tokens` (including special tokens) so no chunk
    is silently truncated by the embedding model.

    Args:
        documents: Input LangChain Document objects (e.g., from `load_pdf_documents()`).
        chunk_size: Maximum character length per chunk.
        chunk_overlap: Character overlap between consecutive chunks.
        separators: Ordered list of split separators.
            Defaults to `["\\n\\n", "\\n", " ", ""]`.
        max_tokens: Target maximum tokens per chunk including special tokens.
            Defaults to `240` (fits inside MiniLM's `256` limit). Set `None` to disable.
        token_overlap: Approximate token overlap when splitting oversized chunks.
        tokenizer_model_name: Tokenizer model identifier for token counting/splitting.
        save_json: If True, persists chunks to `output_path` (or default `chunks.json`).
        output_path: Destination JSON file path when `save_json=True`.

    Returns:
        List of non-empty chunk Document objects with preserved metadata,
        `source`, `source_url`, `page_number`, `chunk_id`, and `character_count`.
    """
    total_docs_loaded = len(documents)
    logger.info("Total documents loaded for splitting: %d", total_docs_loaded)

    if not documents:
        logger.warning("No documents provided to split_documents(); returning empty list.")
        if save_json:
            save_chunks_to_json([], output_path=output_path)
        return []

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
        separators=separators if separators is not None else list(DEFAULT_SEPARATORS),
    )

    raw_chunks = splitter.split_documents(documents)
    tokenizer = load_tokenizer(tokenizer_model_name) if max_tokens is not None else None

    processed_chunks: List[Document] = []
    per_page_counter: Counter[tuple[str, Optional[int]]] = Counter()
    per_source_counts: Counter[str] = Counter()
    chunk_lengths: List[int] = []
    token_split_count = 0

    for chunk in raw_chunks:
        raw_text = (chunk.page_content or "").strip()
        if not raw_text:
            continue

        if tokenizer is not None and max_tokens is not None:
            sub_texts = split_oversized_text_by_tokens(
                raw_text,
                tokenizer=tokenizer,
                max_tokens=max_tokens,
                token_overlap=token_overlap,
            )
            if len(sub_texts) > 1:
                token_split_count += 1
                logger.info(
                    "Token-split oversized chunk (%s p.%s) into %d sub-chunks (max_tokens=%d, overlap=%d).",
                    chunk.metadata.get("source", "unknown"),
                    chunk.metadata.get("page_number", "?"),
                    len(sub_texts),
                    max_tokens,
                    token_overlap,
                )
        else:
            sub_texts = [raw_text]

        for text in sub_texts:
            if not text:
                continue

            metadata = dict(chunk.metadata or {})
            source = str(metadata.get("source") or "unknown")
            source_url = metadata.get("source_url") or SOURCE_URLS.get(source)

            page_number = metadata.get("page_number")
            if page_number is None and isinstance(metadata.get("page"), int):
                page_number = metadata["page"] + 1

            key = (source, page_number)
            chunk_index = per_page_counter[key]
            per_page_counter[key] += 1

            chunk_id = _generate_chunk_id(source, page_number, chunk_index, text)

            metadata["source"] = source
            metadata["source_url"] = source_url
            metadata["page_number"] = page_number
            metadata["chunk_index"] = chunk_index
            metadata["chunk_id"] = chunk_id
            metadata["character_count"] = len(text)

            processed_chunks.append(Document(page_content=text, metadata=metadata))
            per_source_counts[source] += 1
            chunk_lengths.append(len(text))

    total_chunks = len(processed_chunks)
    if chunk_lengths:
        avg_size = sum(chunk_lengths) / total_chunks
        min_size = min(chunk_lengths)
        max_size = max(chunk_lengths)
    else:
        avg_size = 0.0
        min_size = 0
        max_size = 0

    logger.info("Total chunks generated: %d (token-split oversized chunks: %d)", total_chunks, token_split_count)
    for src, count in sorted(per_source_counts.items()):
        logger.info("Chunks generated for %s: %d", src, count)
    logger.info(
        "Chunk size stats (chars) -> avg: %.2f | min: %d | max: %d",
        avg_size,
        min_size,
        max_size,
    )

    if save_json:
        save_chunks_to_json(processed_chunks, output_path=output_path)

    return processed_chunks


def build_knowledge_base_chunks(
    output_path: Optional[Path | str] = None,
    save_extracted_text: bool = False,
) -> List[Document]:
    """Loads knowledge base PDFs via `load_pdf_documents()` and writes chunks JSON."""
    documents = load_pdf_documents(save_extracted_text=save_extracted_text)
    return split_documents(
        documents,
        save_json=True,
        output_path=output_path,
    )


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    build_knowledge_base_chunks()
