# Demo kit: showing GST Copilot to a tax or finance firm

This folder has everything you need for a 15-minute live demo. Every file here was run
through the product, and the results quoted below are what the product actually shows.

| File | What it is | Used in |
|---|---|---|
| `clients.csv` | 6 sample clients with valid GSTINs (monthly and quarterly filers) | Step 2 |
| `team.txt` | 3 sample employees (1 manager, 2 staff) | Step 2 |
| `notice_asmt10.txt` | A sample ASMT-10 scrutiny notice for Acme Traders | Step 4 |
| `purchase_register.csv` | Purchase register with 11 invoices | Step 5 |
| `gstr2b.csv` | GSTR-2B for the same month, with deliberate differences | Step 5 |
| `sales_register.csv` | Sales register with B2B, B2C, export, SEZ, credit notes and RCM | Step 6 |

All names, GSTINs and figures are made up for the demo. They are not real businesses.

---

## 1. Know who you are talking to

A tax or finance firm cares about five things. Open with these, not with features:

1. **Deadlines.** Missing a GSTR-1 or GSTR-3B date costs the client late fees and interest, and it costs the firm the client's trust.
2. **Notices.** A missed reply to ASMT-10 or DRC-01 can turn into a confirmed demand. This is the work partners worry about most.
3. **ITC leakage.** Credit claimed without a match in GSTR-2B is the most common reason for scrutiny notices.
4. **Staff.** Who is doing what, what is overdue, and what happens when someone leaves.
5. **Confidentiality.** Client data must never be visible to anyone outside the firm.

## 2. The one-minute opening

> "Most firms run GST compliance on Excel, WhatsApp and memory. GST Copilot puts every
> client, deadline, notice and reconciliation in one secure workspace for the whole firm.
> In the next 15 minutes I'll take a firm from zero to: a full compliance calendar, a
> department notice read and a reply drafted, a month's ITC reconciled with every
> mismatch explained, and GSTR-1 tables prepared from a sales register."

Then stop talking and show it.

---

## 3. Before the demo (the day before)

- [ ] **Wake the site.** The free Render plan goes to sleep when nobody uses it, and the first visit then takes about a minute. Open the site 5 minutes before the meeting.
- [ ] **Create the demo firm in advance** (for example "Sharma & Associates") and run steps 2 and 3 once, so the dashboard is already full. Do steps 4 to 6 live.
- [ ] **Use fresh team emails.** An email address can belong to only one account on the site. Before each demo, change the emails in `team.txt` (for example add `+demo2` before the `@`).
- [ ] **Update the notice dates.** Open `notice_asmt10.txt` and set the notice date to about 1 week ago and the "on or before" date to about 3 weeks ahead, so the countdown looks realistic.
- [ ] **Try Research (Ask Law) on the live site.** Its law library currently holds the CGST Act as of 30-09-2020 and the CGST Rules as of 24-09-2021, and the free hosting uses a small answer model. If the answers are slow or thin, show this tab last or skip it.
- [ ] Use a laptop with a large screen, zoom the browser to 110%, and close other tabs and notifications.
- [ ] Keep a screen recording of a good run as a backup in case the internet fails.

---

## 4. The 15-minute demo script

### Step 1: The landing page (1 minute)
Open the site's home page and scroll slowly. Point at the moving band of forms and say:
*"These are the forms and processes it covers."* Then click **Get started**.

### Step 2: Set up a firm in 2 minutes (2 minutes)
1. Choose **Register firm**, then enter the firm name, your name, email and a password.
2. Go to **Clients**, choose **Import CSV**, and pick `clients.csv`.
   **Result:** 6 clients are created, each with GSTIN, filing frequency and contact.
3. Go to **Team**, choose **Bulk import**, and paste the lines from `team.txt`.
   **Result:** 3 employees are added with manager and staff roles.

> Say: *"A firm with 200 clients does this from its existing Excel sheet in the same 2 minutes."*

### Step 3: The compliance calendar (2 minutes)
1. Go to **Tasks** and choose **Generate compliance calendar** for the current month.
   **Result:** a task appears for each client and each return due: GSTR-1 and GSTR-3B for monthly filers, and quarterly returns for the QRMP client. Each task has its statutory due date. (With the annual return option ticked, the sample firm got 20 or more tasks.)
2. Open one task, assign it to Ravi, and add a review note.
3. Open the **Dashboard**: it shows open work, what is overdue and each person's workload.

> Say: *"The partner sees the whole firm here. Nobody has to ask for a status update."*

### Step 4: A department notice, read and answered (3 minutes) — the strongest moment
1. Go to **Notices**, choose **Record notice**, paste the text of `notice_asmt10.txt` into
   **Or paste the notice text**, and choose **Read notice**.
2. **Result:** the product reads the notice by itself and fills in:
   - Form **ASMT-10**, reference **ZD291226012345A**, DIN **20261210KA000000123456**
   - Period **FY 2024-25**, amount **₹ 4,52,300**
   - Provisions **section 61, 16(2)(aa), 73, 74** and **rule 99**
   - The reply date, and the client **Acme Traders**, matched by its GSTIN
3. Choose **Save notice and open reply task**. A reply task with a days-left countdown is created automatically.
4. Choose **Generate draft**. **Result:** a structured reply addressed to the Proper Officer, to be filed in **ASMT-11**, with the notice references, the provisions cited, point-wise submissions and a document checklist.

> Say: *"A junior spends an hour on this setup. Here it takes a minute, and the partner
> spends their time on the merits, not the typing."*

### Step 5: ITC reconciliation (3 minutes)
1. Go to **Reconciliation** and upload `purchase_register.csv` and `gstr2b.csv`.
   (Or choose **Load sample data**, which uses the same files.)
2. **Result:** of 11 invoices, **7 match**. The rest are each explained:

| What it found | Invoice | Tax involved | Why it matters |
|---|---|---|---|
| Amount mismatch | A23/26-27/0004, Coral Distributors | ₹ 74,659.96 | Taxable value in the books is ₹ 26,664.27 higher than in GSTR-2B |
| Missing in GSTR-2B | Z22/26-27/0002, Nilgiri Agencies | ₹ 37,733.07 | The supplier has not filed it. Credit is at risk under section 16(2)(aa) |
| Invoice number format | O16/26-27/0012, Coral Traders | ₹ 29,236.19 | Same invoice written differently ("O16 26-27 000012"). Matched, not flagged as missing |
| Missing in books | Q00/26-27/0011, Indus Industries | ₹ 20,400.42 | In GSTR-2B but not booked. Possible unclaimed credit |
| Period difference | A23/26-27/0005, Coral Distributors | ₹ 6,958.60 | Booked in April, appears in May's GSTR-2B |

3. Point out that Lotus Agencies' invoice differs by only **40 paise** and is still matched,
   because of the ₹ 1 tolerance. Then show the **GSTR-3B Table 4 draft** below the results,
   and **Download CSV** for the working papers.

> Say: *"Every mismatch comes with its reason and the provision. This is what an
> article assistant does in Excel over two days."*

### Step 6: GSTR-1 preparation (2 minutes)
1. Go to **Returns**, upload `sales_register.csv`, and enter state code **29**.
2. **Result:** 14 rows become 12 documents, sorted into GSTR-1 tables: 4 B2B, 1 B2CL,
   B2CS, 1 export, a credit note to a registered buyer and one to an unregistered buyer,
   1 reverse-charge document, the HSN summary, and GSTR-3B Table 3.1. The cancelled
   invoice is left out automatically.
3. Under **Return filing**, click **Prepare GSTR-1**, pick Acme Traders, click **Use the
   sample register** and **Prepare return**. Total tax: Rs 65,160.00.
4. Approve it (in a real firm a second manager does this: the preparer cannot), then
   either **Download GSTR-1 JSON** for the portal's "Prepare offline" upload, or, with
   `GSP_MODE=sandbox`, file it in the sandbox: username `acmetraders`, OTP `575757`,
   PAN `ABCDE1234F`, EVC OTP `575757`. The register shows a practice ARN.
   Say: *"Maker-checker, the JSON the portal accepts, and the ARN on record. With a GSP
   contract the same screen files directly."*
5. Click **Prepare GSTR-3B**, pick Acme Traders, click **Use the sample registers**
   (sales, purchase register and GSTR-2B), type **900** under reverse charge IGST, set the
   filing date a few days after the 20th, and click **Prepare GSTR-3B**.
   **Result:** Table 3.1 liability, Table 4 ITC taken only where GSTR-2B supports it
   (unmatched invoices held back in 4(B)(2)), the set-off in the legal order (IGST credit
   first, CGST never against SGST), the reverse charge paid in cash, and interest and
   late fee for the days late. It also cross-checks the month's GSTR-1.
   Say: *"This is the monthly 3B working your team does in Excel, with the challan amount
   at the bottom."*

### Step 6a: Review points and the working paper (1 minute)
1. Open a prepared return. Under **Review points**, raise one, for example *"Why is
   4(B)(2) Rs 20,400? Confirm the supplier has not filed."* The **Approve** button goes
   away until the point is cleared.
2. Answer it and click **Clear**, then **Approve return**.
3. Click **Working paper**. **Result:** one printable page with the figures, the checks,
   the review point and its answer, who prepared, reviewed and filed it and when, the
   audit trail, and the SHA-256 of the JSON file.
   Say: *"This is the file your auditor or peer reviewer asks for. It is produced by the
   work itself, not typed up afterwards."*

### Step 6b: A UAE client, same workspace (1 minute)
1. In **Clients**, click **Add client**, choose country **United Arab Emirates (VAT)**,
   name *Al Noor Trading LLC*, TRN `100123456700003`.
2. In **Returns**, click **Prepare VAT 201 (UAE)**, then **Use the sample registers** and
   **Prepare VAT 201**. **Result:** sales by emirate (boxes 1a to 1g), reverse charge,
   zero-rated and exempt sales, imports, recoverable input tax with entertainment left
   out, and VAT payable of AED 8,215.00. Set a filing date after 28 Jan 2027 to see the
   penalty estimates.
   Say: *"Each client is filed under its own country's rules. India and the UAE today;
   the next country is a pack, not a rebuild."*

### Step 6c: TDS for the same client (1 minute)
1. In **Clients**, open *Acme Traders* and enter TAN `BLRA12345B`. The PAN is filled in
   from the GSTIN. The calendar now shows the 7 Jan TDS deposit and the 31 Jan
   statement.
2. In **Returns**, click **Prepare TDS / TCS** (Form 140 is chosen), then **Use the sample register** and
   **Check and prepare**. **Result:** Q3 FY2026-27 by nature of payment, and the
   exceptions it caught: Rao & Co's professional fees deducted at 5% where 10% applies, Ramesh Transport with
   no PAN (20%), Metro's rent TDS deposited late, and SoftServe's TDS never deposited.
   The total to pay before filing is Rs 25,595.00.
   Say: *"The checks a reviewer does by hand on every TDS return, done before the
   statement leaves the office."*

   Then open **Prepare TDS / TCS** again and choose **Form 143: TCS**. With the sample, it
   finds a scrap dealer with no PAN (5%, not 1%), timber collected at 1% instead of
   2.5%, and a car sale whose TCS was never paid. The total to pay is Rs 22,990.00. A
   Rs 8 lakh car is below the Rs 10 lakh threshold, so it is correctly not flagged.
3. Below the returns list, show the **TDS and TCS rate table**. Change one rate as an
   admin. Say: *"When the Finance Act changes a rate, you change it here the same day.
   The built-in value stays visible and the change is logged."*

### Step 7: Close on trust (1 minute)
Open **Audit Trail** and **Team**. Say:
- *"Every action is recorded, with who did it and when."*
- *"Staff can be limited to only the clients they work on."*
- *"Each firm's data is completely separate, two-step sign-in can be made mandatory, and uploaded registers are processed and discarded, not stored."*

---

## 5. Show the value with their numbers, not ours

Don't quote time savings you can't back up. Ask them, and work it out together:

| Ask them | Their answer |
|---|---|
| How many active GST clients? | ___ |
| Hours per client per month on ITC reconciliation? | ___ |
| Hours per notice to set up a reply (before the merits)? | ___ |
| Notices per month across the firm? | ___ |
| Average staff cost per hour? | ₹ ___ |

**Monthly hours spent today** = clients × reconciliation hours + notices × notice hours.
Then ask: *"If even half of that came back to your team, what is it worth?"*
Let them say the number. A number they calculate themselves is the one they believe.

---

## 6. Questions you will be asked, and honest answers

**"Does it file returns on the GST portal?"**
It prepares GSTR-1 in the portal's JSON format and GSTR-3B with ITC, set-off, interest
and late fee, runs maker-checker approval and keeps
the ARN. Filing is by uploading that JSON on the portal today; direct filing through a
GST Suvidha Provider is built in and switched on once the firm signs with one (the
sandbox shows the steps). No portal passwords are stored: the client's OTP opens each
session.

**"Is our client data safe?"**
Each firm's data is fully separated. There is two-step sign-in, role-based access, an audit
trail, and uploaded registers are not stored. The firm can export or delete all its data at
any time.

**"Is Research (Ask Law) tax advice?"**
No. It gives information from the law's text and quotes the provision so it can be checked.
Judgement stays with the professional. Its law library currently runs up to 2021 and will
be updated.

**"Can it read our existing Excel files?"**
Clients, registers and GSTR-2B are imported from CSV, which Excel saves directly. Share
one of their real file layouts after the demo, and the column mapping can be checked.

**"What does it cost?" / "Can we try it?"**
Offer a **30-day pilot** with one team and 10 to 20 real clients. Agree beforehand on what
success looks like, for example "all of November's returns tracked here and every
reconciliation done here".

---

## 7. Be honest about the limits

Saying these yourself builds more trust than being caught out:
- It does not file directly with GSTN until a GSP is connected; GSTR-2B is uploaded as
  a file.
- The law library needs updating to the latest Act, Rules and circulars.
- The demo runs on free hosting, so the first load can be slow; a paid plan removes that.
- Email reminders need an email service connected before going live.
- TDS and TCS cover Forms 140, 143 and 144. There is no salary TDS (Form 138) yet.
  TDS certificates (Form 16A) come only from TRACES. Statements are uploaded through the
  government's utilities, not filed directly.

---

## 8. After the demo (same day)

Send a short email:

> Thank you for your time today. As discussed, GST Copilot brings your firm's clients,
> deadlines, notices and reconciliations into one secure workspace. I'd like to propose
> a 30-day pilot with [team name] on [number] clients, starting [date]. If you can share
> one sample purchase register and GSTR-2B (with names masked), I'll confirm the import
> works with your format before we start.

Then follow up within 3 working days.
