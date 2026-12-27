# 52. Plans catalog and free trials

Date: 2026-12-27
Status: Accepted

## Context

A firm's plan was free text typed in the admin console, and its seat limit was set by
hand. There was no list of what the platform sells, and no way to give a new firm a
free trial or to see which trials are ending.

## Decision

**Plans** (table `plans`, migration 0021). Each plan has:

- a key (how firms point at it, in `organizations.plan`), a name and a description;
- a seat limit (0 = unlimited);
- a monthly price in rupees, shown only. No payment is taken: a payment provider such
  as Razorpay can come later.
- trial days for new sign-ups, and a sort order.

One plan is the default for new sign-ups: a new firm gets its key, its seats and, if it
has trial days, a trial end date. The migration starts the catalog with "Standard"
(25 seats, no trial, default), so nothing changes until the platform admin edits it.

Rules:

- A plan's key cannot change.
- A plan with firms on it, or the default plan, cannot be deleted.
- Firms on a key that is not in the catalog keep working and show as "custom".

**Trials** (`organizations.trial_ends_at`, a date, or none).

- The platform admin sets, extends or ends a firm's trial on the firm's Plan and seats
  tab. The change appears in the firm's activity, like other platform changes.
- The console's Overview lists trials ending within 7 days or already over. The Firms
  page has an "On trial" filter, and trial status shows next to the plan.
- In the workspace, everyone sees the plan on the Team tab
  (`GET /org/plan`). Owners and admins also get a banner in a trial's last week and
  after it ends; they can close it.

Nothing is switched off when a trial ends. What to do next is a business decision, not
a code path that locks a CA firm out of client data before a filing deadline.

## Consequences

- Changing a plan's seats applies to new sign-ups and to firms moved onto it. Firms
  already on it keep their own limit, so a per-firm exception is never overwritten.
- Billing (invoices, payment, automatic downgrade) is out of scope.
