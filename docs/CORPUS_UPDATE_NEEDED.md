# Statutory Corpus Update Required (Phase 6 Action Plan)

> **Status:** BLOCKED (Official Portal Fetch Requires Manual Download)
> **Current Corpus As-On Date:** `2021-08-31` (CGST Act) / `2021-09-24` (CGST Rules)
> **Impact:** The existing statutory text is over 4 years old. Important amendments introduced by the Finance Acts of 2022, 2023, and 2024 (such as Section 16(4) 30th November ITC cutoff, Section 37(3) and Section 39(9) three-year return rectification limits, and Rule 37A ITC reversal mechanisms) are absent from the underlying text chunks.

---

## 1. Official Documents Required for Download

Please download the latest consolidated PDF files directly from the official Central Board of Indirect Taxes and Customs (CBIC) portals:
- Primary Portal: [https://taxinformation.cbic.gov.in/](https://taxinformation.cbic.gov.in/)
- Alternative Portal: [https://cbic-gst.gov.in/](https://cbic-gst.gov.in/)

### Required Files & Destination Paths:

| Statutory Document | Official Section on CBIC | Destination Path in Repo | Expected Contents |
|---|---|---|---|
| **Central Goods and Services Tax Act, 2017** | *CBIC Portal > Acts > Central Tax* | `corpus/raw/CGST-Act-Updated.pdf` | Consolidated Act updated through latest Finance Act (incorporating s.16(4) 30 Nov amendment). |
| **Central Goods and Services Tax Rules, 2017** | *CBIC Portal > Rules > Central Tax* | `corpus/raw/CGST-Rules-Updated.pdf` | Consolidated Part A Rules updated through latest Notification (incorporating r.37A, r.88B, r.88C). |
| **Integrated Goods and Services Tax Act, 2017** | *CBIC Portal > Acts > Integrated Tax* | `corpus/raw/IGST-Act-Updated.pdf` | Consolidated IGST Act (Section 16 Zero-rated supplies and Place of Supply rules). |

---

## 2. Ingestion & Database Re-Indexing Procedure

Once the updated official PDFs are placed in `corpus/raw/`:

### Step 1: Update `corpus/manifest.csv`
Verify the as-on date printed on Page 1 of each downloaded PDF and compute its SHA-256 hash:
```bash
python -c "import hashlib; print(hashlib.sha256(open('corpus/raw/CGST-Act-Updated.pdf','rb').read()).hexdigest())"
```
Update the corresponding row in `corpus/manifest.csv` with:
- `file`: `raw/CGST-Act-Updated.pdf`
- `sha256`: `<computed_sha256>`
- `verified_as_of`: `<date_printed_on_page_1_YYYY-MM-DD>`

### Step 2: Execute Ingestion
Run the unified corpus ingestion pipeline:
```bash
python -m gst_copilot.ingest corpus/manifest.csv
```
This command:
1. Reads all manifest entries.
2. Extracts text using PyMuPDF and applies PDF structural repairs (OCR artifact cleanup, hyphenation stitching).
3. Chunks text along section boundaries using the production v4 chunker.
4. Generates dense embeddings via BGE-small / FastEmbed.
5. Populates `statutory_documents` and `chunks` tables in PostgreSQL with pgvector embeddings and full-text search tsvectors.

### Step 3: Run Maintenance & Verification
```bash
docker exec -it gst-copilot-eval-db psql -U gst -d gst_copilot -c "ANALYZE chunks; ANALYZE statutory_documents;"
gst-copilot eval-ablations --label v5_post_corpus
```
