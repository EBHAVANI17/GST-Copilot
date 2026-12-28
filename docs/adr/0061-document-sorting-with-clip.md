# ADR 0061: Sort scanned documents by type with CLIP (zero-shot)

Status: accepted (v0.56.0)

## Context

Staff spend time sorting what clients send (photos of invoices, e-way bills, bank
statements, receipts, notices, ID cards) before any of it can be checked or booked.
There is no labelled data to train a classifier, and the set of types changes.

## Decision

1. **Zero-shot CLIP.** Image and text embeddings from CLIP ViT-B/32 through fastembed
   (ONNX, CPU; fastembed is already a dependency for search). A type is a few sentences;
   their embeddings are averaged (prompt ensembling) and the image gets the softmax over
   cosine similarity times CLIP's logit scale (100). No training data; new types are
   sentences.
2. **Say when unsure.** Below `DOC_CLASSIFIER_MIN_CONFIDENCE` (0.45) the answer is
   "Unsure" with the top three guesses, so a person decides.
3. **Advice with each type**: what to do with it in GST terms (book for ITC, report a
   credit note in GSTR-1, track a notice).
4. **Off by default.** ~600 MB model and ~1 GB RAM; not for the 512 MB free host.
   Loaded on first use and kept.
5. **Safety.** Images are sniffed (JPEG, PNG, WebP), 10 MB each, 20 per request,
   decoded by Pillow in a worker thread, never stored. ToolUser sign-in, rate-limited.

YOLO (object detection) was considered for finding fields on an invoice; it would need
labelled boxes to train and adds little over the PDF extraction already in place.

## Verification

- Unit tests with hand-made vectors: nearest description set wins, ties are "Unsure",
  descriptions are embedded once, softmax is stable at logit scale 100.
- API tests: off by default (501), sniffing, size and count limits, an unreadable image
  (422), sign-in.
- Browser test: three photos uploaded in one request; cards with type, confidence and
  an "Unsure" card.

- Real model (fastembed CLIP ViT-B/32, CPU), on 11 test images: 9 drawn documents
  photographed on a desk (2 tax invoices, credit note, e-way bill, bank statement, shop
  receipt, PAN card, cheque, ASMT-10 notice) and 2 real photos of people. 10 labelled
  correctly; the eleventh (people holding papers in an office) came back Unsure, split
  43/43 between tax invoice and not a document. 11 images took 0.5 s after a 2 s load.
  A small drawn set, not a benchmark: real scans are messier.

## Consequences

- It sorts by appearance, not content: same-layout documents (invoice vs credit note)
  can be confused. The confidence and "Unsure" make that visible.
- Later: OCR text (when available) could be combined with the image score.
