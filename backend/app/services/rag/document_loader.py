"""
PDF Document Loader for ScamShield's Cybersecurity Knowledge Base.

Uses LangChain's PyPDFLoader to extract page-by-page text from official
PDF documents while preserving source metadata, skipping empty pages,
and saving extracted text files for inspection.
"""

import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document

logger = logging.getLogger("scamshield.rag.document_loader")

# Resolve default paths relative to backend/
_BACKEND_DIR = Path(__file__).resolve().parents[3]
DEFAULT_DOCUMENTS_DIR = _BACKEND_DIR / "knowledge_base" / "documents"
DEFAULT_EXTRACTED_DIR = _BACKEND_DIR / "knowledge_base" / "extracted_text"


def _write_extracted_text(
    output_path: Path,
    source_filename: str,
    page_docs: List[Document],
) -> None:
    """Writes extracted page text for a single PDF into a readable .txt file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sections: List[str] = [f"Source: {source_filename}\n"]
    for doc in page_docs:
        page_num = doc.metadata.get("page_number", "?")
        sections.append(f"\n{'=' * 60}\n--- Page {page_num} ---\n{'=' * 60}\n{doc.page_content}\n")
    output_path.write_text("".join(sections), encoding="utf-8")


def load_pdf_documents(
    documents_dir: Optional[Path | str] = None,
    output_dir: Optional[Path | str] = None,
    save_extracted_text: bool = True,
) -> List[Document]:
    """
    Loads all PDF files from the knowledge base documents directory using PyPDFLoader.

    Args:
        documents_dir: Directory containing source PDF files.
            Defaults to `backend/knowledge_base/documents`.
        output_dir: Directory where extracted `.txt` files will be saved.
            Defaults to `backend/knowledge_base/extracted_text`.
        save_extracted_text: If True, writes one `.txt` file per PDF.

    Returns:
        List of non-empty LangChain Document objects with preserved metadata
        (`source`, `page`, `page_number`, `source_path`).
    """
    docs_path = Path(documents_dir) if documents_dir is not None else DEFAULT_DOCUMENTS_DIR
    out_path = Path(output_dir) if output_dir is not None else DEFAULT_EXTRACTED_DIR

    if not docs_path.exists() or not docs_path.is_dir():
        logger.error("Knowledge base documents directory not found: %s", docs_path)
        return []

    pdf_files = sorted(docs_path.glob("*.pdf"))
    if not pdf_files:
        logger.warning("No PDF files found in directory: %s", docs_path)
        return []

    all_documents: List[Document] = []
    summaries: List[Dict[str, object]] = []

    for pdf_file in pdf_files:
        if not pdf_file.is_file():
            logger.error("Missing or invalid PDF path: %s", pdf_file)
            continue

        try:
            loader = PyPDFLoader(str(pdf_file))
            raw_pages = loader.load()
        except Exception as exc:
            logger.error(
                "Failed to load PDF '%s' (corrupted or unreadable): %s",
                pdf_file.name,
                exc,
            )
            continue

        pages_processed = len(raw_pages)
        valid_pages: List[Document] = []
        total_chars = 0

        for idx, page_doc in enumerate(raw_pages):
            text = (page_doc.page_content or "").strip()
            if not text:
                continue

            raw_page_index = page_doc.metadata.get("page", idx)
            page_number = raw_page_index + 1 if isinstance(raw_page_index, int) else idx + 1

            metadata = dict(page_doc.metadata)
            metadata["source"] = pdf_file.name
            metadata["source_path"] = str(pdf_file)
            metadata["page"] = raw_page_index
            metadata["page_number"] = page_number

            cleaned_doc = Document(page_content=text, metadata=metadata)
            valid_pages.append(cleaned_doc)
            total_chars += len(text)

        pages_with_text = len(valid_pages)
        logger.info(
            "PDF: %s | Pages processed: %d | Pages with text: %d | Extracted chars: %d",
            pdf_file.name,
            pages_processed,
            pages_with_text,
            total_chars,
        )

        if save_extracted_text and valid_pages:
            txt_file = out_path / f"{pdf_file.stem}.txt"
            _write_extracted_text(txt_file, pdf_file.name, valid_pages)
            logger.info("Saved extracted text to: %s", txt_file)

        all_documents.extend(valid_pages)
        summaries.append(
            {
                "filename": pdf_file.name,
                "pages_processed": pages_processed,
                "pages_with_text": pages_with_text,
                "total_chars": total_chars,
            }
        )

    logger.info(
        "Extraction complete: %d PDF(s) processed, %d non-empty page document(s) loaded.",
        len(summaries),
        len(all_documents),
    )
    return all_documents


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    load_pdf_documents()
