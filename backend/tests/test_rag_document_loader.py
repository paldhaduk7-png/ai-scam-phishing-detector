"""Verification script for STEP 4 PDF text extraction."""

import logging
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.rag.document_loader import (
    DEFAULT_DOCUMENTS_DIR,
    DEFAULT_EXTRACTED_DIR,
    load_pdf_documents,
)

EXPECTED_PDFS = [
    "cert_in_digital_safety.pdf",
    "ai_phishing_guide.pdf",
    "rbi_beware.pdf",
]


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    # 1. Verify expected source PDFs exist
    missing = [name for name in EXPECTED_PDFS if not (DEFAULT_DOCUMENTS_DIR / name).is_file()]
    assert not missing, f"Missing expected PDF(s): {missing}"

    # 2. Run extraction and save .txt files
    docs = load_pdf_documents(
        documents_dir=DEFAULT_DOCUMENTS_DIR,
        output_dir=DEFAULT_EXTRACTED_DIR,
        save_extracted_text=True,
    )
    assert len(docs) > 0, "No documents were extracted."

    # 3. Verify metadata and non-empty text
    sources_seen = set()
    for doc in docs:
        assert doc.page_content.strip(), "Found empty page_content after loading."
        assert "source" in doc.metadata, "Missing 'source' metadata."
        assert "page" in doc.metadata, "Missing 'page' metadata."
        assert "page_number" in doc.metadata, "Missing 'page_number' metadata."
        sources_seen.add(doc.metadata["source"])

    for pdf_name in EXPECTED_PDFS:
        assert pdf_name in sources_seen, f"No text extracted from {pdf_name}"
        txt_path = DEFAULT_EXTRACTED_DIR / f"{Path(pdf_name).stem}.txt"
        assert txt_path.is_file(), f"Missing extracted text file: {txt_path}"
        content = txt_path.read_text(encoding="utf-8")
        assert len(content.strip()) > 100, f"Extracted text file is unexpectedly short: {txt_path}"
        preview = " ".join(content[:500].split())[:220]
        print(f"\n[OK] {txt_path.name} ({len(content):,} chars)")
        print(f"     Preview: {preview}...")

    # 4. Verify graceful handling of missing directory and corrupted PDF
    empty_result = load_pdf_documents(
        documents_dir=DEFAULT_DOCUMENTS_DIR / "__nonexistent__",
        save_extracted_text=False,
    )
    assert empty_result == [], "Expected empty list for missing directory."

    import tempfile
    with tempfile.TemporaryDirectory() as tmpdir:
        corrupt_pdf = Path(tmpdir) / "corrupt.pdf"
        corrupt_pdf.write_bytes(b"not a real pdf file content")
        corrupt_result = load_pdf_documents(documents_dir=tmpdir, save_extracted_text=False)
        assert corrupt_result == [], "Expected empty list for corrupted PDF."

    print("\nALL STEP 4 CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
