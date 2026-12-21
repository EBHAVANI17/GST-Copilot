# 42. Review points and working papers

Date: 2026-12-21
Status: Accepted

## Context

Maker-checker (ADR 0039) records who approved a return, but not what the reviewer
questioned or how it was answered. Auditors, peer reviewers and the firm's own partners
ask for a working paper per return: the figures, the checks, the review points and their
answers, who signed off and when, and a way to tie the paper to the file that was filed.
Today that lives in emails and Excel.

## Decision

- **Review points** (`filing_notes`, migration 0014): any member who can see a return
  can raise a point while it is `prepared`. While any point is open the return cannot be
  approved (409). The preparer, the reviewer who raised it, or a manager clears it, with
  an optional response. Raising and clearing are in the audit trail and in the firm's
  data export.
- **Working paper** (`GET /filings/{id}/workpaper`): a printable HTML page (save as PDF
  from the browser) with:
  1. the figures, in the return's own layout (GSTR-1 totals, GSTR-3B Tables 3.1, 4 and
     6.1, VAT 201 boxes);
  2. checks and warnings;
  3. review points with responses;
  4. sign-off: prepared, reviewed and approved, filed, with names and times;
  5. the SHA-256 of the return JSON exactly as downloaded, so the paper ties to the file;
  6. the audit trail for this return;
  7. the assumptions behind the figures.
  Unapproved returns are marked DRAFT. All text is escaped. Opening the paper is itself
  recorded in the audit trail.
- The paper is generated when asked for, from stored data, so it always matches the
  current state; it is not stored.

## Consequences

- A reviewer's questions and the answers stay with the return, and approval cannot skip
  them.
- An auditor gets one document per return, and can check the filed JSON against the hash.
- Not covered yet: attaching evidence files to a point, and locking a whole period.
