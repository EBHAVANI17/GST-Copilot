# Sorting client documents by type (ADR 0061)

Clients send a pile of photos and scans. On the **Invoices** page, under **Sort client
documents**, drop up to 20 at once. Each comes back labelled as one of these:

Tax invoice · Credit or debit note · E-way bill · Bank statement · Shop receipt ·
Notice or letter · PAN card or ID · Cheque · Not a document

Each label comes with how sure the model is and what to do next. When the best guess is
under 45% the card says **Unsure** and lists the likely types: check those by eye.

## How it works

CLIP (OpenAI's image-text model, ViT-B/32) puts pictures and sentences in the same
space. Each type is described by two or three sentences ("an e-way bill printout with a
QR code, vehicle number and transporter details"); a photo gets the type whose
sentences it is closest to. Nothing is trained, so adding a type means adding a
sentence in `src/gst_copilot/vision/doctype.py`.

It sorts by how a page looks. It does not read the numbers on it: an invoice and a
credit note with the same layout can be confused. Use Invoice details to check a
tax invoice's contents.

## Turning it on

```
DOC_CLASSIFIER=clip
DOC_CLASSIFIER_MIN_CONFIDENCE=0.45   # below this: "Unsure"
DOC_CLASSIFIER_CACHE_DIR=/data/models   # optional: keep the download between restarts
```

The model (about 600 MB, from Hugging Face through fastembed, ONNX on CPU) downloads on
first use; the first sort takes a minute, later ones well under a second per image. It
needs about 1 GB of RAM: **leave it off on Render's 512 MB free plan**. Off, the card
explains how to turn it on.

## Privacy

Images are read in memory and dropped; nothing is stored or sent anywhere. The model
runs inside the app. Same sign-in and rate limit as the other tools.

## API

```
GET  /documents/types       {"enabled": bool, "types": [{"key", "title", "advice"}]}
POST /documents/classify    multipart "files" (1-20 JPEG/PNG/WebP, 10 MB each)
                            -> {"results": [{"filename", "key", "title", "confidence",
                                             "advice", "top": [...]}]}
```
