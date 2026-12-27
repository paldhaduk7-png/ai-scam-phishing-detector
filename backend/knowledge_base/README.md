# ScamShield Cybersecurity Knowledge Base

This directory stores trusted, official PDF reference documents used as the initial knowledge base for ScamShield's upcoming RAG (Retrieval-Augmented Generation) integration.

## Directory Structure

```text
backend/knowledge_base/
├── README.md
└── documents/
    ├── cert_in_digital_safety.pdf
    ├── ai_phishing_guide.pdf
    └── rbi_beware.pdf
```

## Documents

| Document Name | Source Organization | Original Source URL | Document Purpose | Download Status |
| --- | --- | --- | --- | --- |
| `cert_in_digital_safety.pdf` | Indian Computer Emergency Response Team (CERT-In) | https://www.cert-in.org.in/PDF/CSH_Booklet25.pdf | Official digital safety and cyber hygiene booklet covering everyday online threats, safe practices, and scam prevention. | Downloaded & verified (`12,415,852` bytes / ~11.84 MB, valid PDF header `%PDF-` and trailer `%%EOF`) |
| `ai_phishing_guide.pdf` | Indian Computer Emergency Response Team (CERT-In) | https://cert-in.org.in/PDF/AI_booklet.pdf | Official guide on AI-related cyber risks, AI-enabled phishing/scams, and defensive awareness. | Downloaded & verified (`6,602,419` bytes / ~6.30 MB, valid PDF header `%PDF-` and trailer `%%EOF`) |
| `rbi_beware.pdf` | Reserve Bank of India (RBI) | https://www.rbi.org.in/commonman/Upload/english/Content/PDFs/English%20BEAWARE.pdf | RBI "BE(A)WARE" booklet detailing common financial fraud modus operandi (phishing, SMS/UPI scams, fake links) and precautions. | Downloaded & verified (`2,836,686` bytes / ~2.71 MB, valid PDF header `%PDF-` and trailer `%%EOF`) |

## Notes

- All documents are sourced from official Government of India / Reserve Bank of India publications.
- Processing steps (PDF text extraction, chunking, embeddings, vector indexing, and RAG chains) are intentionally deferred to subsequent steps.
