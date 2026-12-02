# Statutory Corpus (v5)

**Corpus as-on dates (per document, from PDF page 1):**

| doc_id | Document | As-on date | File | SHA-256 |
|---|---|---|---|---|
| CGST-ACT-2017 | CGST Act, 2017 | 2025-05-26 | raw/cgst-act-2025-05-26.pdf | 7c5f25425c67244e1621a3e142602350e70309a24c68833d475bf7a3c997725f |
| CGST-RULES-2017 | CGST Rules, 2017 Part A | 2022-12-26 | raw/cgst-rules-2022-12-26.pdf | 15d84725555549f9a1448723575db8a9dd4b231f278be3ef61915c3483380b94 |
| IGST-ACT-2017 | IGST Act, 2017 | 2025-05-23 | raw/igst-act-2025-05-23.pdf | 484d62b82b2108d4fd79461d1d1e0067ba110562f9e5773d9cacba0e379ac92c |
| CIRC-193-2023 | Circular 193/05/2023-GST | 2023-07-17 | raw/circular-193-2023.pdf | fe59fb59d059ed10f27d52482a00f6d24d92e4f6a594dc0d95211e2c781b57e0 |
| CIRC-170-2022 | Circular 170/02/2022-GST | 2022-07-06 | raw/circular-170-2022.pdf | bc1587af824f7ab1a174436b070843d64ac855d7e6992cb9ce0c43f944b7fffc |

**Provenance (real URLs actually fetched, with TLS handling):**

| doc_id | Fetched from (actual URL) | Retrieved on | TLS |
|---|---|---|---|
| CGST-ACT-2017 | https://www.mahagst.gov.in/public/uploads/mvatservices/1760513164CGST_Act.pdf | 2026-12-02 | Verified via certifi CA bundle (curl --cacert); sha256 re-checked |
| IGST-ACT-2017 | https://www.mahagst.gov.in/public/uploads/mvatservices/1760350876IGST_Act.pdf | 2026-12-02 | Verified via certifi CA bundle; sha256 re-checked |
| CGST-RULES-2017 | Manual download from CBIC portal (user-supplied) | 2026-12-02 | User-fetched; sha256 recorded |
| CIRC-193-2023 | CBIC portal (user-supplied) | 2026-12-02 | User-fetched |
| CIRC-170-2022 | CBIC portal (user-supplied) | 2026-12-02 | User-fetched |

`source_url` is intentionally left blank in the manifest (the loader requires the column) to avoid guessed
URLs; the real fetched URLs are recorded here. No certificate verification was disabled for the committed
files: the initial `curl -k` downloads were re-fetched with the certifi CA bundle and the sha256 of the Act
and IGST files matched exactly. The Maharashtra Rules copy (as on 2019-10-09) was older than the committed
2022-12-26 Rules and was discarded.

## Old-name → new-name table

| Old name | New name | Notes |
|---|---|---|
| CGST-Act-Updated.pdf / CGST -ACT download.pdf | raw/cgst-act-2025-05-26.pdf | superseded 2022 Act replaced by 2025-05-26 consolidated Act |
| CGST-Rules-Updated.pdf / CGST- RULES. download.pdf | raw/cgst-rules-2022-12-26.pdf | 2022-12-26 Rules (newer than 2019 mahagst copy) |
| IGST-Act-Updated.pdf / igst_act (...).pdf | raw/igst-act-2025-05-23.pdf | 2020 IGST replaced by 2025-05-23 consolidated IGST Act |
| Circular-170-02-2022-GST.pdf | raw/circular-170-2022.pdf | rename only |

## Archived baselines (not in manifest)

- `corpus/archive/2021/` — 2021-08-31 Act, 2021-09-24 Rules (frozen v4 baseline, 1,197 chunks).
- `corpus/archive/2020/` — 2020-03-27 IGST Act.

The 2021 PDFs are retained so the v4 (2021) evaluation remains reproducible from disk.

## Stray default-database ingest (port 5432)

An early ingest attempt wrote to the default app DB (`gst-copilot-db-1`, port 5432) before `DATABASE_URL`
was pointed at the eval container. That DB now contains a mixed corpus (CGST-ACT 541, CGST-RULES 571,
IGST 60, CIRC-170 14, CIRC-193 11 = 1,197 chunks) that does **not** correspond to either the frozen 2021
baseline or the v5 corpus. Do not query it for evaluation. The authoritative corpora are:
`gst_copilot` (5434, frozen 2021 baseline, 1,197 chunks) and `gst_copilot_v5` (5434, 1,242 chunks).
