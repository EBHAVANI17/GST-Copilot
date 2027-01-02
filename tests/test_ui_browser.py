"""Browser tests of the web UI against a real server and Postgres (M12, ADR 0036).

Run with: pytest -m ui   (needs `pip install playwright` and `playwright install chromium`,
a migrated database in DATABASE_URL, and no other server on the chosen port).
Set PLAYWRIGHT_CHROMIUM_PATH to use an already-installed Chromium.
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.ui
playwright = pytest.importorskip("playwright.sync_api")

PASSWORD = "Str0ng-Passw0rd!"
SAMPLE = Path(__file__).parent / "fixtures" / "sales_register_sample.csv"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# The platform admin for this run (the test database outlives one run).
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PLATFORM_EMAIL = f"ui-platform-{uuid.uuid4().hex[:8]}@example.in"


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    port = _free_port()
    env = {
        **os.environ,
        "AUTH_REQUIRED": "true",
        "WARMUP_ENABLED": "false",
        "EMBEDDING_PROVIDER": "fake",
        "RERANKER": "fake",
        "EMAIL_BACKEND": "console",
        "RATE_LIMIT_ENABLED": "false",
        "GSP_MODE": "sandbox",
        # Google sign-in is offered; Microsoft is not (no credentials).
        "GOOGLE_CLIENT_ID": "ui-test-client",
        "GOOGLE_CLIENT_SECRET": "ui-test-secret",
        "MICROSOFT_CLIENT_ID": "",
        "MICROSOFT_CLIENT_SECRET": "",
        "PLATFORM_ADMIN_EMAILS": PLATFORM_EMAIL,
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "gst_copilot.api.main:app", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.fail("server did not start")
        yield base
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture
def page(server: str) -> Iterator[Any]:
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_PATH"),
            # ADR 0060: a fake microphone (a test tone) that needs no permission prompt.
            args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
        )
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        # ADR 0053: anything the Content-Security-Policy blocks fails the test.
        page.on(
            "console",
            lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None,
        )
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{server}/ui/")
        yield page
        browser.close()
        assert errors == [], errors


def _until(page: Any, fn: str, timeout: float = 10.0) -> None:
    """Wait until a JS function returns true. Playwright's wait_for_function evaluates a
    string with eval, which the page's Content-Security-Policy blocks (ADR 0053)."""
    end = time.monotonic() + timeout
    while not page.evaluate(fn):
        assert time.monotonic() < end, f"timed out waiting for {fn}"
        time.sleep(0.05)


def _signup(page: Any, firm: str) -> str:
    email = f"ui-{uuid.uuid4().hex[:10]}@example.in"
    page.click('[data-auth-mode="signup"]')
    page.fill("#signup-firm", firm)
    page.fill("#signup-name", "Ui Owner")
    page.fill("#signup-email", email)
    page.fill("#signup-password", PASSWORD)
    page.click("#signup-form button[type=submit]")
    page.wait_for_selector("#user-menu:not(.hidden)")
    # Signing in loads the workspace and then opens the dashboard; a tab clicked
    # before that is switched back, so wait until it has finished.
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    return email


def test_signup_client_and_draft_returns(page: Any) -> None:
    _signup(page, "UI Test Firm")
    # The session is an HttpOnly cookie: page scripts cannot see it.
    assert "gstc_session" not in page.evaluate("document.cookie")
    page.click('[data-tab="tab-clients"]')
    page.click("#btn-new-client")
    page.fill("#cf-name", "Acme Traders")
    page.fill("#cf-gstin", "29ABCCE1234F1ZY")
    page.click("#client-form button[type=submit]")
    page.wait_for_selector("#clients-table >> text=Acme Traders")
    page.select_option("#client-context-select", label="Acme Traders (29ABCCE1234F1ZY)")

    page.click('[data-tab="tab-returns"]')
    page.set_input_files("#input-sales", str(SAMPLE))
    page.click("#returns-submit")
    page.wait_for_selector("#returns-output:not(.hidden)")
    text = page.text_content("#returns-output") or ""
    assert "282000.00" in text and "State 29" in text


def test_two_factor_sign_in(page: Any) -> None:
    from gst_copilot.workspace import twofactor

    email = _signup(page, "UI 2FA Firm")
    page.click("#user-menu-btn")
    page.click("#btn-two-factor")
    page.fill("#tf-password", PASSWORD)
    page.click("#tf-setup-form button[type=submit]")
    page.wait_for_selector("#tf-step2:not(.hidden)")
    secret = (page.text_content("#tf-secret") or "").replace(" ", "")
    page.fill("#tf-code", twofactor.code_at(secret, twofactor.current_step()))
    page.click("#tf-enable-form button[type=submit]")
    page.wait_for_selector(".tf-codes")
    page.click("#tf-done")

    page.click("#user-menu-btn")
    page.click("#btn-logout")
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("#mfa-form:not(.hidden)")
    page.fill("#mfa-code", twofactor.code_at(secret, twofactor.current_step() + 1))
    page.click("#mfa-form button[type=submit]")
    page.wait_for_selector("#user-menu:not(.hidden)")


def test_reconcile_with_sample_data(page: Any) -> None:
    # "Load sample data" must fill the required file boxes, or the browser blocks the submit.
    _signup(page, "UI Recon Firm")
    page.click('[data-tab="tab-reconcile"]')
    page.click("#load-sample-recon")
    page.click("#recon-submit")
    page.wait_for_selector("#recon-results-container:not(.hidden)")
    assert "Tax / Amount Mismatch" in page.inner_text("#recon-results-container")


def test_gstr1_filing_in_sandbox(page: Any) -> None:
    # Prepare, approve (a one-person firm may approve its own), upload and file with EVC.
    _signup(page, "UI Filing Firm")
    page.click('[data-tab="tab-clients"]')
    page.click("#btn-new-client")
    page.fill("#cf-name", "Acme Traders")
    page.fill("#cf-gstin", "29ABCCE1234F1ZY")
    page.click("#client-form button[type=submit]")
    page.wait_for_selector("#clients-table >> text=Acme Traders")
    if page.is_visible("#drawer-close"):
        page.click("#drawer-close")
    page.click('[data-tab="tab-returns"]')
    page.wait_for_selector("#filings-table >> text=No returns prepared")
    page.click("#btn-new-filing")
    page.click("#fn-sample")
    _until(page, "() => document.getElementById('fn-file').files.length === 1")
    page.click("#fn-submit")
    page.wait_for_selector("#fd-approve")
    assert "65,160.00" in page.inner_text("#drawer-body")
    page.click("#fd-approve")
    page.fill("#fd-user", "acmetraders")
    page.fill("#fd-otp", "575757")
    page.click("#fd-upload button[type=submit]")
    page.fill("#fd-pan", "ABCDE1234F")
    page.fill("#fd-evc", "575757")
    page.click("#fd-file button[type=submit]")
    page.wait_for_selector("text=Practice run in the GSP sandbox")
    page.click("#drawer-close")
    assert "SANDBOX-AA29112026" in page.inner_text("#filings-table")


def test_gstr3b_prepare_with_sample_registers(page: Any) -> None:
    _signup(page, "UI 3B Firm")
    page.click('[data-tab="tab-clients"]')
    page.click("#btn-new-client")
    page.fill("#cf-name", "Acme Traders")
    page.fill("#cf-gstin", "29ABCCE1234F1ZY")
    page.click("#client-form button[type=submit]")
    page.wait_for_selector("#clients-table >> text=Acme Traders")
    if page.is_visible("#drawer-close"):
        page.click("#drawer-close")
    page.click('[data-tab="tab-returns"]')
    page.click("#btn-new-3b")
    page.click("#f3-sample")
    _until(page, "() => document.getElementById('f3-2b').files.length === 1")
    page.fill("#f3-rcm-igst", "900")
    page.click("#f3-submit")
    page.wait_for_selector("#g3-setoff")
    body = page.inner_text("#drawer-body")
    assert "Total cash to pay" in body and "4(C) Net ITC" in body
    assert "No GSTR-1 for 2026-11" in body
    page.click("#drawer-close")
    assert "GSTR-3B" in page.inner_text("#filings-table")


def test_uae_vat201_prepare(page: Any) -> None:
    _signup(page, "UI UAE Firm")
    page.click('[data-tab="tab-clients"]')
    page.click("#btn-new-client")
    page.fill("#cf-name", "Al Noor Trading LLC")
    page.select_option("#cf-country", "AE")
    assert page.inner_text("#cf-gstin-label") == "TRN"
    page.fill("#cf-gstin", "100123456700003")
    page.click("#client-form button[type=submit]")
    page.wait_for_selector("#clients-table >> text=UAE VAT")
    if page.is_visible("#drawer-close"):
        page.click("#drawer-close")
    page.click('[data-tab="tab-returns"]')
    page.click("#btn-new-vat")
    page.click("#fv-sample")
    _until(page, "() => document.getElementById('fv-purchases').files.length === 1")
    page.fill("#fv-file-on", "2027-01-20")
    page.click("#fv-submit")
    page.wait_for_selector("#vat-net")
    body = page.inner_text("#drawer-body")
    assert "AED 8,215.00" in body and "TRN" in body
    page.click("#fd-approve")
    page.wait_for_selector("text=Submit on EmaraTax")
    assert not page.is_visible("#fd-upload")  # no GSP route for UAE VAT
    page.click("#drawer-close")
    assert "VAT 201" in page.inner_text("#filings-table")


def test_review_point_and_working_paper(page: Any) -> None:
    _signup(page, "UI Review Firm")
    page.click('[data-tab="tab-clients"]')
    page.click("#btn-new-client")
    page.fill("#cf-name", "Acme Traders")
    page.fill("#cf-gstin", "29ABCCE1234F1ZY")
    page.click("#client-form button[type=submit]")
    page.wait_for_selector("#clients-table >> text=Acme Traders")
    if page.is_visible("#drawer-close"):
        page.click("#drawer-close")
    page.click('[data-tab="tab-returns"]')
    page.click("#btn-new-filing")
    page.click("#fn-sample")
    _until(page, "() => document.getElementById('fn-file').files.length === 1")
    page.click("#fn-submit")
    page.wait_for_selector("#fd-note-form")
    page.fill("#fd-note-text", "Tie the B2B total to the sales ledger")
    page.click("#fd-note-form button[type=submit]")
    page.wait_for_selector("#fd-notes >> text=open")
    assert not page.is_visible("#fd-approve")  # blocked while a point is open
    page.fill("[id^=fd-reply-]", "Agreed to the ledger")
    page.click("[data-clear]")
    page.wait_for_selector("#fd-approve")
    page.click("#fd-approve")
    page.wait_for_selector("#drawer-body >> text=Approved")
    with page.expect_popup() as popup:
        page.click("#fd-workpaper")
    paper = popup.value
    paper.wait_for_load_state()
    text = paper.inner_text("body")
    assert "Review points" in text and "Agreed to the ledger" in text and "SHA-256" in text


def test_tds_statement(page: Any) -> None:
    _signup(page, "UI TDS Firm")
    page.click('[data-tab="tab-clients"]')
    page.click("#btn-new-client")
    page.fill("#cf-name", "Acme Traders")
    page.fill("#cf-gstin", "29ABCCE1234F1ZY")
    page.fill("#cf-tan", "blra12345b")
    page.click("#client-form button[type=submit]")
    page.wait_for_selector("#clients-table >> text=Acme Traders")
    if page.is_visible("#drawer-close"):
        page.click("#drawer-close")
    page.click('[data-tab="tab-returns"]')
    page.click("#btn-new-tds")
    page.wait_for_selector("#ft-sample")
    assert "BLRA12345B" in page.inner_text("#ft-client")
    page.click("#ft-sample")
    _until(page, "() => document.getElementById('ft-file').files.length === 1")
    page.click("#ft-submit")
    page.wait_for_selector("#tds-total")
    assert "25,595.00" in page.inner_text("#tds-total")
    assert page.locator("#tds-exceptions tbody tr").count() >= 4
    assert "TAN" in page.inner_text("#drawer-body")
    # The same drawer prepares a TCS statement (Form 143).
    page.click("#drawer-close")
    page.click("#btn-new-tds")
    page.select_option("#ft-form-kind", "TCS143")
    page.wait_for_selector("text=Collectee register")
    page.click("#ft-sample")
    _until(page, "() => document.getElementById('ft-file').files.length === 1")
    page.click("#ft-submit")
    page.wait_for_selector("#tds-total >> text=22,990.00")
    assert "5% applies" in page.inner_text("#tds-exceptions")
    # An admin changes a rate for the firm; the built-in value stays visible.
    page.click("#drawer-close")
    page.click("[data-tds-edit=PROF_FEES]")
    page.fill("#tr-rate", "7.5")
    page.click("#tr-save")
    page.wait_for_selector("#tds-rates-table >> text=7.5%")
    assert page.locator("#tds-rates-table .badge").count() == 1


def test_sign_in_with_google_button_and_errors(page: Any, server: str) -> None:
    page.wait_for_selector("#sso-google:not(.hidden)")
    assert page.locator("#sso-microsoft").is_hidden()
    assert page.get_attribute("#sso-google", "href") == "/auth/sso/google/start"
    # The provider redirect itself needs the internet; check where it would go.
    r = page.request.get(f"{server}/auth/sso/google/start", max_redirects=0)
    assert r.status == 303 and r.headers["location"].startswith(
        "https://accounts.google.com/o/oauth2/v2/auth?client_id=ui-test-client"
    )
    # Coming back with a refusal explains it on the sign-in screen.
    # The fixture already opened /ui/: a hash-only change would not reload the page,
    # and the hash is read at start-up, as after a real sign-in redirect. Load it fresh.
    page.goto("about:blank")
    page.goto(f"{server}/ui/#sso-error=no-account")
    page.wait_for_selector("#auth-error:not(.hidden)")
    assert "Ask your firm's admin to add you" in page.inner_text("#auth-error")
    assert page.evaluate("window.location.hash") == ""
    # A background request refused while signed out must not clear that message.
    assert page.evaluate("fetch('/clients').then((r) => r.status)") == 401
    page.wait_for_timeout(300)
    assert page.locator("#auth-error").is_visible()
    assert "Ask your firm's admin to add you" in page.inner_text("#auth-error")


def test_platform_users_super_admin(page: Any, server: str) -> None:
    # Another firm signs up on its own (outside this browser).
    other = f"ui-rao-{uuid.uuid4().hex[:8]}@example.in"
    req = urllib.request.Request(
        f"{server}/auth/signup",
        data=json.dumps(
            {
                "firm_name": "Rao Associates",
                "full_name": "Rao Owner",
                "email": other,
                "password": PASSWORD,
            }
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as r:  # noqa: S310 (local test server)
        assert r.status == 201
    # The platform admin signs up and opens Platform > Users.
    page.click('[data-auth-mode="signup"]')
    page.fill("#signup-firm", "Platform Owner Co")
    page.fill("#signup-name", "Platform Owner")
    page.fill("#signup-email", PLATFORM_EMAIL)
    page.fill("#signup-password", PASSWORD)
    page.click("#signup-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click("#nav-platform")
    page.wait_for_selector("#platform-stats .ws-stat")
    page.click("#open-admin")
    # The admin console: overview first.
    page.wait_for_selector("body[data-ready='1']", state="attached")
    page.wait_for_selector("#chart svg")
    page.click('.nav-item[data-route="users"]')
    page.wait_for_selector("#u-table tbody tr")
    page.fill("#u-q", other)
    _until(page, "() => document.querySelectorAll('#u-table tbody tr').length === 1")
    assert "Rao Associates" in page.inner_text("#u-table")
    page.click("#u-table tbody tr")
    page.wait_for_selector("#panel:not([hidden]) [data-act='reset-password']")
    page.click("[data-act='reset-password']")
    page.click("#dialog-ok")
    page.wait_for_selector("#u-secret")
    assert len(page.inner_text("#u-secret").strip()) >= 10
    page.click("#panel-close")
    # The firm's page shows its people and the change.
    page.click("#u-table tbody tr a.link")
    page.wait_for_selector(".hero h1 >> text=Rao Associates")
    page.click("[data-tab='activity']")
    page.wait_for_selector("#fd-tab >> text=reset the password for Rao Owner")
    page.click('.nav-item[data-route="log"]')
    page.wait_for_selector("#l-card >> text=reset the password for Rao Owner")


def _api_signup(server: str, firm: str, name: str, email: str) -> None:
    req = urllib.request.Request(
        f"{server}/auth/signup",
        data=json.dumps(
            {"firm_name": firm, "full_name": name, "email": email, "password": PASSWORD}
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req):  # noqa: S310 (local test server)
            pass
    except urllib.error.HTTPError as err:  # already signed up by another test
        assert err.code == 409, err.code


def test_support_ticket_round_trip(page: Any, server: str) -> None:
    _api_signup(server, "Platform Owner Co", "Platform Owner", PLATFORM_EMAIL)
    # A firm raises a ticket from Help and support.
    _signup(page, "Ticket Firm")
    page.click("#nav-support")
    page.wait_for_selector("#support-table tbody")
    page.click("#btn-new-ticket")
    page.fill("#tk-subject", "Cannot download GSTR-1 JSON")
    page.select_option("#tk-category", "filing")
    page.fill("#tk-body", "The download button does nothing.")
    page.click("#ticket-form button[type=submit]")
    page.wait_for_selector(".support-thread >> text=The download button does nothing.")
    # ADR 0055: attach a screenshot to the ticket.
    page.set_input_files(
        "#tk-file",
        {"name": "portal-error.png", "mimeType": "image/png", "buffer": PNG_BYTES},
    )
    page.wait_for_selector(".support-thread .file-chip >> text=portal-error.png")
    page.click("#drawer-close")
    page.wait_for_selector("#support-table >> text=Cannot download GSTR-1 JSON")

    # The platform admin answers in the console (a second browser session).
    admin = page.context.browser.new_page(viewport={"width": 1400, "height": 1000})
    admin.goto(f"{server}/ui/")
    admin.wait_for_selector("#login-form:not(.hidden)")
    admin.fill("#login-email", PLATFORM_EMAIL)
    admin.fill("#login-password", PASSWORD)
    admin.click("#login-form button[type=submit]")
    admin.wait_for_selector("body[data-ws-ready='1']", state="attached")
    admin.goto(f"{server}/ui/admin.html#/support")
    admin.wait_for_selector("#t-table >> text=Cannot download GSTR-1 JSON")
    admin.click("#t-table tbody tr >> text=Cannot download GSTR-1 JSON")
    admin.wait_for_selector("#composer")
    # The admin sees the firm's file and can download it.
    with admin.expect_download() as dl:
        admin.click(".file-chip >> text=portal-error.png")
    assert dl.value.suggested_filename == "portal-error.png"
    admin.set_input_files(
        "#c-file",
        {"name": "steps.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.7\n%..."},
    )
    admin.wait_for_selector(".msg.staff .file-chip >> text=steps.pdf")
    admin.click("[data-mode='note']")
    admin.fill("#c-body", "Check the browser console.")
    admin.click("#c-send")
    admin.wait_for_selector(".msg.note >> text=Check the browser console.")
    admin.fill("#c-body", "Fixed: please try again.")
    admin.click("#c-send")
    admin.wait_for_selector(".msg.staff >> text=Fixed: please try again.")
    assert "Waiting on customer" in admin.inner_text(".page-head")

    # The firm sees the reply, never the internal note, and marks it solved.
    page.click("#support-table tbody tr")
    page.wait_for_selector(".support-thread >> text=Fixed: please try again.")
    assert "browser console" not in page.inner_text(".support-thread")
    page.click("#tk-resolve")
    page.wait_for_selector(".support-meta >> text=Resolved")


def test_announcement_and_system_status(page: Any, server: str) -> None:
    _api_signup(server, "Platform Owner Co", "Platform Owner", PLATFORM_EMAIL)
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", PLATFORM_EMAIL)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    title = f"Maintenance {uuid.uuid4().hex[:6]}"
    page.goto(f"{server}/ui/admin.html#/system")
    page.wait_for_selector("[data-check='email']")
    assert "Platform admins" in page.inner_text("#content")
    page.goto(f"{server}/ui/admin.html#/announcements")
    page.click("#a-new")
    page.fill("#a-title", title)
    page.fill("#a-body", "Sunday 10 pm to 11 pm IST")
    page.select_option("#a-level", "maintenance")
    page.click("#a-form button[type=submit]")
    page.wait_for_selector(f"#a-card >> text={title}")
    assert "Live" in page.inner_text("#a-card")

    # Any firm sees the banner, and can close it.
    firm = page.context.browser.new_page(viewport={"width": 1400, "height": 1000})
    firm.goto(f"{server}/ui/")
    _signup(firm, "Banner Firm")
    firm.wait_for_selector(f"#announcements >> text={title}")
    firm.click(f"[data-ann] >> text={title} >> xpath=.. >> xpath=.. >> .ann-close")
    firm.wait_for_selector(f"#announcements >> text={title}", state="detached")


def test_quick_search_and_firm_notes(page: Any, server: str) -> None:
    _api_signup(server, "Platform Owner Co", "Platform Owner", PLATFORM_EMAIL)
    firm = f"Kolkata Desk {uuid.uuid4().hex[:6]}"
    _api_signup(server, firm, "Sourav Ghosh", f"ui-kd-{uuid.uuid4().hex[:8]}@example.in")
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", PLATFORM_EMAIL)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.goto(f"{server}/ui/admin.html#/overview")
    page.wait_for_selector("body[data-ready='1']", state="attached")
    # Ctrl+K: type part of the firm's name, Enter opens it.
    page.keyboard.press("Control+k")
    page.wait_for_selector("#palette:not([hidden])")
    page.fill("#palette-q", firm[-6:])
    page.wait_for_selector(".palette-group >> text=Firms")
    page.keyboard.press("Enter")
    page.wait_for_selector(f".hero h1 >> text={firm}")
    page.click("[data-tab='notes']")
    page.fill("#fd-note", "Renewal call in March")
    page.check("#fd-note-pin")
    page.click("#fd-note-form button[type=submit]")
    page.wait_for_selector(".note.pinned >> text=Renewal call in March")
    # "/" opens it too; a page name works.
    page.keyboard.press("Escape")
    page.click("body")
    page.keyboard.press("/")
    page.fill("#palette-q", "system")
    page.keyboard.press("Enter")
    page.wait_for_selector("[data-check='email']")


def test_plans_and_trial_reminder(page: Any, server: str) -> None:
    _api_signup(server, "Platform Owner Co", "Platform Owner", PLATFORM_EMAIL)
    tag = uuid.uuid4().hex[:6]
    firm, owner = f"Trial Firm {tag}", f"ui-trial-{tag}@example.in"
    _api_signup(server, firm, "Kavya Rao", owner)
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", PLATFORM_EMAIL)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    # Add a plan in the console.
    page.goto(f"{server}/ui/admin.html#/plans")
    page.wait_for_selector("#pl-new")
    page.click("#pl-new")
    page.fill("#pl-name", f"Growth {tag}")
    assert page.input_value("#pl-key") == f"growth-{tag}"
    page.fill("#pl-seats", "12")
    page.fill("#pl-price", "2499")
    page.click("#pl-form button[type=submit]")
    page.wait_for_selector(f".plan-card >> text=Growth {tag}")
    # Move the firm to it and give it a week's trial.
    page.keyboard.press("Control+k")
    page.fill("#palette-q", firm)
    page.wait_for_selector(".palette-group >> text=Firms")
    page.keyboard.press("Enter")
    page.wait_for_selector(f".hero h1 >> text={firm}")
    page.click("[data-tab='settings']")
    page.select_option("#fd-plan", f"growth-{tag}")
    assert page.input_value("#fd-seats") == "12"
    page.click("#fd-form button[type=submit]")
    page.wait_for_selector(f".hero >> text=Growth {tag} plan")
    page.click("[data-tab='settings']")
    page.click("[data-extend='7']")
    page.click("#fd-trial-form button[type=submit]")
    page.wait_for_selector(".hero >> text=Trial: 7 days left")
    # The firm's owner sees the reminder and their plan.
    page.context.clear_cookies()
    page.goto(f"{server}/ui/")
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", owner)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector(".announcement >> text=Your free trial ends in 7 days")
    page.click("[data-ann-close^='trial-']")
    page.wait_for_selector("[data-ann^='trial-']", state="detached")
    page.click("#nav-team")
    page.wait_for_selector(f"#team-seats >> text=Growth {tag} plan, free trial until")


def test_email_log_and_background_jobs(page: Any, server: str) -> None:
    _api_signup(server, "Platform Owner Co", "Platform Owner", PLATFORM_EMAIL)
    req = urllib.request.Request(
        f"{server}/auth/forgot",
        data=json.dumps({"email": PLATFORM_EMAIL}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req):  # noqa: S310 (local test server)
        pass
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", PLATFORM_EMAIL)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.goto(f"{server}/ui/admin.html#/emails")
    page.wait_for_selector("#e-table tr[data-email] >> text=Reset your GST Copilot password")
    page.click("#e-chips [data-chip='sent']")
    page.wait_for_selector("#e-table .pill.ok >> text=Sent")
    page.click("#e-retry-due")
    page.wait_for_selector(".toast >> text=Nothing is due for a retry.")
    page.click('.nav-item[data-route="system"]')
    page.wait_for_selector("#s-jobs tr[data-job='due-reminders']")
    page.wait_for_selector("#s-errors")
    page.wait_for_selector("[data-check='errors']")


def test_confirm_email_and_signed_in_devices(page: Any, server: str) -> None:
    """ADR 0054: the confirm-email reminder, the link, and the list of devices."""
    from gst_copilot.workspace.security import sign_blob

    tag = uuid.uuid4().hex[:6]
    email = f"ui-verify-{tag}@example.in"
    _api_signup(server, f"Verify Firm {tag}", "Neha Joshi", email)
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.wait_for_selector("#announcements >> text=Confirm your email address")
    page.click("#btn-verify-resend")
    page.wait_for_selector(f"text=We sent a new link to {email}")
    # Signed-in devices: this browser is listed as the current one.
    page.click("#user-menu-btn")
    page.click("#btn-devices")
    page.wait_for_selector(".device-row.current >> text=This device")
    page.click("#drawer-close")
    # The link from the email confirms the address and the reminder goes.
    uid = page.evaluate("fetch('/auth/me').then((r) => r.json()).then((m) => m.user.id)")
    token = sign_blob({"uid": uid, "email": email}, 3600, "verify-email")
    page.goto("about:blank")  # an email link opens a fresh page
    page.goto(f"{server}/ui/#verify={token}")
    page.wait_for_selector("text=Your email address is confirmed")
    page.wait_for_selector("#announcements >> text=Confirm your email address", state="detached")


def test_sidebar_collapses_and_slides_in(page: Any, server: str) -> None:
    """ADR 0056: the workspace sidebar collapses to icons (remembered), opens as a
    drawer on phones; the console sidebar collapses too."""
    _api_signup(server, "Platform Owner Co", "Platform Owner", PLATFORM_EMAIL)
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", PLATFORM_EMAIL)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    width = "document.getElementById('app-sidebar').getBoundingClientRect().width"
    page.wait_for_timeout(400)
    assert page.evaluate(width) > 200
    page.click("#sidebar-toggle")
    page.wait_for_selector(".app-layout.shell.sb-mini", state="attached")
    _until(page, f"() => {width} < 90")
    assert page.get_attribute("[data-tab='tab-tasks']", "title") == "Tasks"
    page.click("[data-tab='tab-tasks']")
    page.wait_for_selector("#tab-tasks.active", state="attached")
    page.reload()
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    assert page.evaluate("document.querySelector('.app-layout').classList.contains('sb-mini')")
    page.keyboard.press("Control+b")
    page.wait_for_selector(".app-layout.shell:not(.sb-mini)", state="attached")

    # On a phone the sidebar is a drawer: open, pick a section, it closes.
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_selector("#sidebar-open", state="visible")
    page.click("#sidebar-open")
    page.wait_for_selector(".app-layout.sb-open-m", state="attached")
    page.click("[data-tab='tab-clients']")
    page.wait_for_selector(".app-layout:not(.sb-open-m)", state="attached")
    page.wait_for_selector("#tab-clients.active", state="attached")
    page.set_viewport_size({"width": 1400, "height": 1000})

    # The admin console's sidebar collapses as well.
    page.goto(f"{server}/ui/admin.html#/overview")
    page.wait_for_selector("#collapse-btn")
    page.click("#collapse-btn")
    page.wait_for_selector("#console.mini", state="attached")
    page.reload()
    page.wait_for_selector("#console.mini", state="attached")
    page.click("#collapse-btn")
    page.wait_for_selector("#console:not(.mini)", state="attached")


def _api(server: str, path: str, body: dict[str, Any] | None, token: str | None = None) -> Any:
    """POST the body, or GET when there is none."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        f"{server}{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req) as r:  # noqa: S310 (local test server)
        return json.loads(r.read() or b"null")


def test_bell_shows_and_opens_an_assigned_task(page: Any, server: str) -> None:
    """ADR 0057: a teammate assigns a task; the bell counts it and opens it."""
    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    owner_email, kavya = f"ui-bell-{tag}@example.in", f"ui-kavya-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Bell Firm {tag}",
            "full_name": "Arun Iyer",
            "email": owner_email,
            "password": PASSWORD,
        },
    )["token"]
    # The admin sets the password (this server emails invites instead of showing one).
    member = _api(
        server,
        "/org/users",
        {"email": kavya, "full_name": "Kavya Rao", "password": PASSWORD},
        owner,
    )
    g = "29AABCB1234K1Z"
    client = _api(server, "/clients", {"name": "Bharat Mills", "gstin": g + check_char(g)}, owner)
    _api(
        server,
        "/tasks",
        {
            "client_id": client["id"],
            "title": "Reply to ASMT-10",
            "assignee_id": member["user"]["id"],
        },
        owner,
    )

    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", kavya)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.wait_for_selector("#bell-count:not([hidden]) >> text=1")
    page.click("#bell-btn")
    item = page.locator('.bell-item.unread:has-text("Arun Iyer assigned you")')
    item.wait_for()
    assert "Bharat Mills" in page.inner_text("#bell-list")
    item.click()
    page.wait_for_selector("#drawer-title >> text=Reply to ASMT-10")
    page.wait_for_selector("#bell-count", state="hidden")
    page.click("#drawer-close")
    page.click("#bell-btn")
    page.click("[data-bell-filter='unread']")
    page.wait_for_selector(".bell-empty >> text=You are all caught up.")


def test_quick_search_finds_and_opens(page: Any, server: str) -> None:
    """ADR 0057: Ctrl+K finds a client by GSTIN and jumps to sections."""
    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    email = f"ui-qs-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Search Firm {tag}",
            "full_name": "Isha Menon",
            "email": email,
            "password": PASSWORD,
        },
    )["token"]
    g = "33AACCK7890R1Z"
    gstin = g + check_char(g)
    _api(server, "/clients", {"name": f"Kaveri Exports {tag}", "gstin": gstin}, owner)
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.keyboard.press("Control+k")
    page.wait_for_selector("#qs:not([hidden])")
    page.fill("#qs-input", gstin[2:10].lower())
    page.wait_for_selector(f".qs-hit.on >> text=Kaveri Exports {tag}")
    page.keyboard.press("Enter")
    page.wait_for_selector("#qs", state="hidden")
    page.wait_for_selector(f"#drawer-title >> text=Kaveri Exports {tag}")
    page.click("#drawer-close")
    # Sections by name: arrow down to the second match and open it.
    page.click("#qs-open")
    page.fill("#qs-input", "re")
    page.wait_for_selector(".qs-group >> text=Go to")
    page.wait_for_selector(".qs-title >> text=Dashboard", state="detached")  # filtered
    titles = page.locator(".qs-hit .qs-title").all_inner_texts()
    assert titles[:3] == ["Research", "Reconciliation", "Returns"]
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    page.wait_for_selector("#tab-reconcile.active", state="attached")
    # Escape closes without moving.
    page.keyboard.press("Control+k")
    page.keyboard.press("Escape")
    page.wait_for_selector("#qs", state="hidden")


SPEECH_STUB = """
window.__spoken = [];
window.speechSynthesis.speak = (u) => {
  window.__spoken.push({ text: u.text, lang: u.lang });
  window.__utterance = u;
};
window.speechSynthesis.cancel = () => {
  const u = window.__utterance;
  window.__utterance = null;
  if (u) u.dispatchEvent(new Event('end'));
};
"""


def test_ask_by_voice_and_listen_to_the_answer(page: Any, server: str) -> None:
    """ADR 0060: the mic records real audio and fills the question; Listen reads the
    answer without citation tags. The transcription server is faked at the network."""
    tag = uuid.uuid4().hex[:6]
    email = f"ui-voice-{tag}@example.in"
    _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Voice Firm {tag}",
            "full_name": "Deepa Nair",
            "email": email,
            "password": PASSWORD,
        },
    )
    uploads: list[bytes] = []

    def fake_transcribe(route: Any) -> None:
        uploads.append(route.request.post_data_buffer or b"")
        route.fulfill(
            json={
                "text": "Can I claim ITC on GSTR-3B?",
                "raw": "can i claim i t c on g s t r three b",
                "language": "en",
                "duration_ms": 640.0,
                "provider": "openai",
            }
        )

    page.route(
        "**/voice/config",
        lambda r: r.fulfill(
            json={"stt": "server", "tts": "browser", "max_seconds": 60, "language": "en-IN"}
        ),
    )
    page.route("**/voice/transcribe", fake_transcribe)
    page.add_init_script(SPEECH_STUB)
    page.goto(f"{server}/ui/")
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click(".nav-tab[data-tab='tab-ask']")

    page.click("#ask-mic")
    page.wait_for_selector("#ask-mic[data-state='recording']")
    page.wait_for_selector("#ask-voice-status >> text=Listening")
    page.wait_for_timeout(1200)  # record a little of the fake microphone
    page.click("#ask-mic")
    page.wait_for_selector("#ask-mic[data-state='idle']")
    assert page.input_value("#ask-input") == "Can I claim ITC on GSTR-3B?"
    assert page.inner_text("#ask-voice-status") == "Check the question, then press Ask."
    # A real recording went up: WebM, which starts with the EBML magic bytes.
    assert len(uploads) == 1 and b"\x1a\x45\xdf\xa3" in uploads[0]

    # Listen: reads the answer aloud in Indian English, without citation tags.
    page.evaluate("""() => {
      document.getElementById('ask-result-container').classList.remove('hidden');
      const a = document.getElementById('ask-answer-text');
      a.dataset.raw = '**Yes.** ITC is allowed u/s 16 [CGST-ACT-2017#16] on Rs. 5,000.';
      a.textContent = 'Yes. ITC is allowed';
    }""")
    page.click("#ask-listen")
    page.wait_for_selector("#ask-listen.on >> text=Stop reading")
    spoken = page.evaluate("window.__spoken")
    assert spoken == [
        {"text": "Yes. ITC is allowed under section 16 on rupees 5,000.", "lang": "en-IN"}
    ]
    page.click("#ask-listen")
    page.wait_for_selector("#ask-listen:not(.on) >> text=Listen")


def test_sort_client_documents(page: Any, server: str, tmp_path: Any) -> None:
    """ADR 0061: photos dropped on the Invoices page come back labelled by type; an
    unsure one is marked for a person to check. The model is faked at the network."""
    from PIL import Image

    tag = uuid.uuid4().hex[:6]
    email = f"ui-docs-{tag}@example.in"
    _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Docs Firm {tag}",
            "full_name": "Arjun Rao",
            "email": email,
            "password": PASSWORD,
        },
    )
    paths = []
    for name, color in (("inv1.jpg", "white"), ("ewb.jpg", "yellow"), ("blur.jpg", "gray")):
        p = tmp_path / name
        Image.new("RGB", (60, 80), color).save(p, "JPEG")
        paths.append(str(p))
    sent: list[str] = []

    def guess(key: str, title: str, c: float) -> dict[str, Any]:
        return {"key": key, "title": title, "confidence": c}

    def fake_classify(route: Any) -> None:
        sent.append(route.request.headers.get("content-type", ""))
        inv, ewb = guess("tax_invoice", "Tax invoice", 0.91), guess("eway_bill", "E-way bill", 0.83)
        route.fulfill(
            json={
                "results": [
                    {
                        "filename": "inv1.jpg",
                        **inv,
                        "advice": "Check it in Invoice details.",
                        "top": [inv, guess("receipt", "Shop receipt", 0.05)],
                    },
                    {
                        "filename": "ewb.jpg",
                        **ewb,
                        "advice": "Match it to its invoice.",
                        "top": [ewb, inv],
                    },
                    {
                        "filename": "blur.jpg",
                        "key": "unsure",
                        "title": "Unsure",
                        "confidence": 0.31,
                        "advice": "Could be a receipt; check it by eye.",
                        "top": [guess("receipt", "Shop receipt", 0.31), inv],
                    },
                ]
            }
        )

    page.route(
        "**/documents/types",
        lambda r: r.fulfill(
            json={
                "enabled": True,
                "types": [{"key": "tax_invoice", "title": "Tax invoice", "advice": "x"}],
            }
        ),
    )
    page.route("**/documents/classify", fake_classify)
    page.goto(f"{server}/ui/")
    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click(".nav-tab[data-tab='tab-invoice']")
    page.set_input_files("#input-docsort", paths)
    page.wait_for_selector(".docsort-card >> nth=2")
    # The three photos went up in one multipart request.
    assert len(sent) == 1 and sent[0].startswith("multipart/form-data")
    types = [" ".join(t.split()) for t in page.locator(".docsort-type").all_inner_texts()]
    assert types == ["Tax invoice 91%", "E-way bill 83%", "Unsure 31%"]
    assert page.locator(".docsort-card.unsure").count() == 1
    assert "Also possible: Shop receipt 31%" in page.inner_text(".docsort-card.unsure")
    assert page.inner_text("#docsort-status") == "Done. 1 needs a look by eye."
    assert page.locator(".docsort-card img").first.get_attribute("src").startswith("blob:")


def test_task_calendar_month_view_and_download(page: Any, server: str) -> None:
    """ADR 0065: tasks on a month grid, and the same tasks as a calendar file."""
    from datetime import date, timedelta

    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    email = f"ui-cal-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Cal Firm {tag}",
            "full_name": "Asha Nair",
            "email": email,
            "password": PASSWORD,
        },
    )["token"]
    g = "29AABCC1234K1Z"
    client = _api(server, "/clients", {"name": "Coastal Foods", "gstin": g + check_char(g)}, owner)
    today = date.today()
    next_month = (today.replace(day=1) + timedelta(days=32)).replace(day=10)
    for i in range(4):  # four on one day: three show, then "+1 more"
        _api(
            server,
            "/tasks",
            {
                "client_id": client["id"],
                "title": f"GSTR-1 batch {i + 1}",
                "due_date": today.isoformat(),
            },
            owner,
        )
    _api(
        server,
        "/tasks",
        {"client_id": client["id"], "title": "GSTR-9 annual", "due_date": next_month.isoformat()},
        owner,
    )

    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click("[data-tab='tab-tasks']")
    page.select_option("#task-filter-assignee", "")
    page.click("[data-task-view='calendar']")
    page.wait_for_selector("#tasks-calendar:not(.hidden)")
    assert page.locator("#tasks-list").is_hidden()

    day = page.locator(f".ws-cal-day[data-day='{today.isoformat()}']")
    day.locator(".ws-cal-chip").first.wait_for()
    assert "ws-cal-today" in (day.get_attribute("class") or "")
    assert day.locator(".ws-cal-chip:visible").count() == 3
    day.locator(".ws-cal-more", has_text="+1 more").click()
    assert day.locator(".ws-cal-chip:visible").count() == 4
    assert "4 tasks due this month" in page.inner_text("#cal-note")

    page.click("#cal-next")
    page.wait_for_selector(".ws-cal-chip >> text=GSTR-9 annual")
    page.click(".ws-cal-chip >> text=GSTR-9 annual")
    page.wait_for_selector("#drawer-title >> text=GSTR-9 annual")
    page.click("#drawer-close")

    page.click("#btn-task-ics")
    page.wait_for_selector("#drawer-title >> text=Add to my calendar")
    with page.expect_download() as dl:
        page.click("#cal-download")
    path = dl.value.path()
    body = open(path, encoding="utf-8").read()
    assert dl.value.suggested_filename == "gst-copilot-tasks.ics"
    assert body.startswith("BEGIN:VCALENDAR") and body.count("BEGIN:VEVENT") == 5

    # ADR 0066: a live link the calendar app keeps fetching.
    page.check("input[name='cal-scope'][value='all']")
    page.click("#cal-link-make")
    page.wait_for_selector("#cal-link-url")
    assert page.locator(".ws-cal-scope").is_hidden()
    url = page.input_value("#cal-link-url")
    assert "/calendar/feed/gcf_" in url and url.endswith(".ics")
    google = page.get_attribute("#cal-link-google", "href") or ""
    assert google.startswith("https://calendar.google.com/calendar/r?cid=webcal")
    assert (page.get_attribute("#cal-link-webcal", "href") or "").startswith("webcal://")
    feed = page.request.get(url)
    assert feed.status == 200 and feed.text().count("BEGIN:VEVENT") == 5
    # Reopened: the link is not shown again, only that it is on.
    page.click("#drawer-close")
    page.click("#btn-task-ics")
    page.wait_for_selector("#drawer-body .badge >> text=On")
    assert page.locator("#cal-link-url").count() == 0
    page.click("#cal-link-off")
    page.wait_for_selector("#cal-link-make >> text=Make my private link")
    assert page.request.get(url).status == 404
    page.click("#drawer-close")

    # The choice is remembered.
    page.reload()
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click("[data-tab='tab-tasks']")
    page.wait_for_selector("#tasks-calendar:not(.hidden)")


def test_ask_a_client_for_documents(page: Any, server: str, tmp_path: Any) -> None:
    """ADR 0067: staff ask for papers; the client uploads with no account; staff see them."""
    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    email = f"ui-docs-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Docs Firm {tag}",
            "full_name": "Kiran Rao",
            "email": email,
            "password": PASSWORD,
        },
    )["token"]
    g = "27AABCD1234K1Z"
    client = _api(
        server,
        "/clients",
        {"name": "Gupta Steels", "gstin": g + check_char(g), "contact_phone": "98765 43210"},
        owner,
    )

    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click("[data-tab='tab-clients']")
    page.click(f"[data-client='{client['id']}']")
    page.wait_for_selector("#dr-ask")
    page.click("#dr-ask")
    page.fill("#dr-title", "Purchase invoices, Dec 2026")
    page.fill("#dr-note", "Both branches please")
    page.click("#dr-form button[type=submit]")
    page.wait_for_selector("#dr-link")
    link = page.input_value("#dr-link")
    assert "/ui/upload.html#gdr_" in link
    wa = page.get_attribute("#dr-wa", "href") or ""
    assert wa.startswith("https://wa.me/919876543210?text=") and "upload.html" in wa

    # The client: a fresh browser with no sign-in.
    pdf = tmp_path / "bill-001.pdf"
    pdf.write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF")
    other = page.context.browser.new_context(viewport={"width": 390, "height": 844})
    up = other.new_page()
    errors: list[str] = []
    up.on("pageerror", lambda e: errors.append(str(e)))
    up.on(
        "console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None
    )
    up.goto(link)
    up.wait_for_selector("#up-main:not(.hidden)")
    assert up.inner_text("#up-title") == "Purchase invoices, Dec 2026"
    assert up.inner_text("#up-client") == "Gupta Steels"
    assert "Both branches please" in up.inner_text("#up-note")
    up.set_input_files("#up-files", str(pdf))
    up.wait_for_selector("#up-send:not([disabled])")
    up.fill("#up-name", "Mr. Gupta")
    up.click("#up-send")
    up.wait_for_selector("#up-status.ok")
    assert "Sent 1 file" in up.inner_text("#up-status")
    assert "1 file received so far" in up.inner_text("#up-received")
    # A broken link explains itself.
    up.goto(link.split("#")[0] + "#gdr_" + "A" * 43)
    up.reload()
    up.wait_for_selector("#up-gone:not(.hidden)")
    other.close()
    assert errors == [], errors

    # Back at the firm: the file is on the client.
    page.click("#drawer-close")
    page.click(f"[data-client='{client['id']}']")
    page.wait_for_selector(".dr-doc-name >> text=bill-001.pdf")
    assert "from Mr. Gupta" in page.inner_text(".dr-docs")
    assert "1 file received" in page.inner_text(".dr-reqs")
    with page.expect_download() as dl:
        page.click(".dr-doc-name >> text=bill-001.pdf")
    assert dl.value.suggested_filename == "bill-001.pdf"


def test_landing_arc_cursor_trail(page: Any, server: str) -> None:
    """The dotted flight-path cursor trail: drawn while the mouse moves, gone at rest,
    never in the way of clicks, and off for reduced motion and touch screens."""
    count = (
        "(() => { const c = document.querySelector('canvas.arc-cursor');"
        " const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;"
        " let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n; })()"
    )
    page.goto(server + "/")
    page.wait_for_selector("canvas.arc-cursor", state="attached")
    for i in range(25):
        page.mouse.move(200 + i * 20, 400 - i * 8)
    assert page.evaluate(count) > 0
    assert (
        page.evaluate("getComputedStyle(document.querySelector('canvas.arc-cursor')).pointerEvents")
        == "none"
    )
    page.wait_for_timeout(1300)
    assert page.evaluate(count) == 0
    for kw in ({"reduced_motion": "reduce"}, {"has_touch": True, "is_mobile": True}):
        ctx = page.context.browser.new_context(**kw)
        other = ctx.new_page()
        other.goto(server + "/")
        other.wait_for_load_state("load")
        assert other.evaluate("document.querySelectorAll('canvas.arc-cursor').length") == 0
        ctx.close()


def test_waiting_on_clients_and_reminders(page: Any, server: str) -> None:
    """ADR 0068: the dashboard lists requests still open; staff remind a client by email
    and turn automatic reminders off from the client panel."""
    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    email = f"ui-chase-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Chase Firm {tag}",
            "full_name": "Kiran Rao",
            "email": email,
            "password": PASSWORD,
        },
    )["token"]
    g = "27AABCK1234K1Z"
    client = _api(
        server,
        "/clients",
        {
            "name": "Kapoor Textiles",
            "gstin": g + check_char(g),
            "contact_email": "accounts@kapoor.example",
        },
        owner,
    )
    _api(
        server,
        f"/clients/{client['id']}/document-requests",
        {"title": "Bank statement, Nov 2026"},
        owner,
    )

    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click("[data-tab='tab-dashboard']")
    page.wait_for_selector("#dash-waiting-card:not(.hidden)")
    row = page.locator("#dash-waiting [data-dr-client]")
    assert "Kapoor Textiles" in row.inner_text() and "Nothing yet" in row.inner_text()
    assert "1 open request, 1 with nothing received" in page.inner_text("#dash-waiting-sum")
    row.click()  # opens the client
    page.wait_for_selector("[data-dr-remind]:not([disabled])")
    assert page.is_checked("[data-dr-auto]")
    page.click("[data-dr-remind]")
    page.wait_for_selector(".dr-req-sub >> text=reminded 1 time")
    # A second reminder straight away is refused, with a reason.
    page.click("[data-dr-remind]")
    page.wait_for_selector("text=A reminder went out in the last 12 hours")
    page.uncheck("[data-dr-auto]")
    page.wait_for_selector("text=Automatic reminders off.")
    reqs = _api(server, f"/clients/{client['id']}/document-requests", None, owner)
    assert reqs[0]["auto_remind"] is False and reqs[0]["reminders_sent"] == 1


def test_monthly_request_and_send_link_again(page: Any, server: str) -> None:
    """ADR 0069: set up a monthly request, pause it, and send an open request's link
    again on WhatsApp."""
    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    email = f"ui-month-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Month Firm {tag}",
            "full_name": "Kiran Rao",
            "email": email,
            "password": PASSWORD,
        },
    )["token"]
    g = "27AABCM1234K1Z"
    client = _api(
        server,
        "/clients",
        {"name": "Mehta Traders", "gstin": g + check_char(g), "contact_phone": "9876543210"},
        owner,
    )
    made = _api(
        server, f"/clients/{client['id']}/document-requests", {"title": "Bank statement"}, owner
    )

    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click("[data-tab='tab-clients']")
    page.click(f"[data-client='{client['id']}']")

    # Send the link again.
    page.wait_for_selector("[data-dr-share]")
    page.click("[data-dr-share]")
    page.wait_for_selector("#dr-link")
    assert page.input_value("#dr-link") == made["url"]
    assert (page.get_attribute("#dr-wa", "href") or "").startswith(
        "https://wa.me/919876543210?text="
    )

    # Monthly requests.
    page.click("#dr-month-edit")
    assert page.input_value("#dr-month-title") == "Purchase and sales invoices, {month}"
    page.select_option("#dr-month-day", "5")
    page.click("#dr-month-form button[type=submit]")
    page.wait_for_selector(".dr-month-sum >> text=Every month on the 5th")
    assert "Next: \u201cPurchase and sales invoices," in page.inner_text(".dr-month-sum")
    assert "you will be told to send the link" in page.inner_text(".dr-month-sum")
    page.click("#dr-month-pause")
    page.wait_for_selector(".dr-month-sum >> text=Paused")
    sched = _api(server, f"/clients/{client['id']}/document-schedule", None, owner)
    assert sched["day_of_month"] == 5 and sched["active"] is False
    page.once("dialog", lambda d: d.accept())
    page.click("#dr-month-stop")
    page.wait_for_selector("#dr-month-edit >> text=Ask every month")


def test_bulk_document_requests(page: Any, server: str) -> None:
    """ADR 0070: tick clients on the Clients tab, ask them all once, then set a monthly
    request for them."""
    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    email = f"ui-bulk-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Bulk Firm {tag}",
            "full_name": "Kiran Rao",
            "email": email,
            "password": PASSWORD,
        },
    )["token"]
    ids = []
    for name, pan in [
        ("Arora Foods", "AABCA1111A"),
        ("Bansal Steel", "AABCB2222B"),
        ("Chopra Mills", "AABCC3333C"),
    ]:
        g = "27" + pan + "1Z"
        ids.append(
            _api(server, "/clients", {"name": name, "gstin": g + check_char(g)}, owner)["id"]
        )

    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click("[data-tab='tab-clients']")
    page.wait_for_selector(f"[data-client-sel='{ids[0]}']")
    assert page.is_hidden("#client-bulkbar")
    page.check(f"[data-client-sel='{ids[0]}']")
    page.check(f"[data-client-sel='{ids[1]}']")
    assert page.inner_text("#client-bulk-count") == "2 clients selected"
    assert page.is_hidden("#detail-drawer.open")  # ticking does not open a client
    page.click("#client-bulk-ask")
    page.wait_for_selector("#drb-form")
    page.fill("#drb-title", "Annual return papers")
    page.click("#drb-go")
    page.wait_for_selector("#drb-result >> text=Asked 2 of 2")
    assert page.locator(".dr-bulk-list li").count() == 2
    page.click("#drb-done")

    # Select all, then set them to monthly.
    page.check("#client-sel-all")
    assert page.inner_text("#client-bulk-count") == "3 clients selected"
    page.click("#client-bulk-ask")
    page.check("input[name='drb-mode'][value='monthly']")
    assert page.input_value("#drb-title") == "Purchase and sales invoices, {month}"
    page.select_option("#drb-day", "7")
    page.click("#drb-go")
    page.wait_for_selector("#drb-result >> text=Monthly request set for 3 of 3")
    for cid in ids:
        sc = _api(server, f"/clients/{cid}/document-schedule", None, owner)
        assert sc["day_of_month"] == 7
    reqs = _api(server, f"/clients/{ids[2]}/document-requests", None, owner)
    assert reqs == []  # Chopra was not in the first, one-off request


def test_new_from_clients_inbox(page: Any, server: str) -> None:
    """ADR 0071: files a client sends show on the dashboard until someone checks them."""
    import httpx

    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    email = f"ui-inbox-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Inbox Firm {tag}",
            "full_name": "Kiran Rao",
            "email": email,
            "password": PASSWORD,
        },
    )["token"]
    g = "27AABCI4444I1Z"
    cid = _api(server, "/clients", {"name": "Iyer Textiles", "gstin": g + check_char(g)}, owner)[
        "id"
    ]
    made = _api(
        server, f"/clients/{cid}/document-requests", {"title": "Bank statement, Dec 2026"}, owner
    )
    tok = made["url"].split("#", 1)[1]
    pdf = b"%PDF-1.4\n%test\n"
    r = httpx.post(
        f"{server}/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=[
            ("files", ("hdfc-dec.pdf", pdf, "application/pdf")),
            ("files", ("icici-dec.pdf", pdf + b"2", "application/pdf")),
        ],
        data={"sender_name": "Mr Iyer"},
    )
    assert r.status_code == 201, r.text

    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("#dash-inbox-card:not(.hidden)")
    assert page.inner_text("#dash-inbox-sum") == "2 files from 1 client"
    assert page.locator(".dr-inbox-row").count() == 2
    page.locator("[data-dr-inbox-check]").first.click()
    page.wait_for_selector("#dash-inbox-sum >> text=1 file from 1 client")
    assert page.inner_text("#dash-inbox-sum") == "1 file from 1 client"

    # In the client panel the other file is marked New; checking it empties the card.
    page.click(".dr-inbox-client")
    page.wait_for_selector(".dr-doc-new")
    assert page.locator(".dr-doc-new").count() == 1
    assert page.text_content(".dr-new-count") == "1 new"
    page.click(".dr-doc-new [data-dr-check]")
    page.wait_for_selector(".dr-doc-new", state="detached")
    assert page.locator("[data-dr-to='0']").count() == 2  # both can be marked new again
    assert _api(server, "/client-documents", None, owner) == []


def test_checklist_request(page: Any, server: str, tmp_path: Any) -> None:
    """ADR 0072: the firm asks for three things; the client ticks them off as they upload."""
    from gst_copilot.recon.gstin import check_char

    tag = uuid.uuid4().hex[:6]
    email = f"ui-check-{tag}@example.in"
    owner = _api(
        server,
        "/auth/signup",
        {
            "firm_name": f"Check Firm {tag}",
            "full_name": "Kiran Rao",
            "email": email,
            "password": PASSWORD,
        },
    )["token"]
    g = "27AABCJ5555J1Z"
    cid = _api(server, "/clients", {"name": "Jain Electricals", "gstin": g + check_char(g)}, owner)[
        "id"
    ]

    page.wait_for_selector("#login-form:not(.hidden)")
    page.fill("#login-email", email)
    page.fill("#login-password", PASSWORD)
    page.click("#login-form button[type=submit]")
    page.wait_for_selector("body[data-ws-ready='1']", state="attached")
    page.click("[data-tab='tab-clients']")
    page.click(f"[data-client='{cid}']")
    page.click("#dr-ask")
    page.fill("#dr-title", "December papers")
    page.fill("#dr-items", "Sales invoices\nPurchase invoices\n\nBank statement\n")
    page.click("#dr-form button[type=submit]")
    page.wait_for_selector("#dr-link")
    link = page.input_value("#dr-link")
    assert page.inner_text(".dr-items-sum") == "0 of 3 items received"

    pdf = tmp_path / "sales-dec.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%checklist\n")
    other = page.context.browser.new_context(viewport={"width": 390, "height": 844})
    up = other.new_page()
    errors: list[str] = []
    up.on("pageerror", lambda e: errors.append(str(e)))
    up.on(
        "console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None
    )
    up.goto(link)
    up.wait_for_selector("#up-check:not(.hidden)")
    assert up.inner_text("#up-check-head") == "3 items still needed, of 3"
    assert up.locator("#up-check-list li").count() == 3
    assert up.input_value("#up-item") == "Sales invoices"  # the first missing item
    up.set_input_files("#up-files", str(pdf))
    up.click("#up-send")
    up.wait_for_selector("#up-status.ok")
    assert up.inner_text("#up-check-head") == "2 items still needed, of 3"
    assert up.locator("#up-check-list li.done").count() == 1
    assert up.input_value("#up-item") == "Purchase invoices"  # moves on to the next
    other.close()
    assert errors == [], errors

    page.click("#drawer-close")
    page.click(f"[data-client='{cid}']")
    page.wait_for_selector(".dr-items-sum >> text=1 of 3 items received")
    assert page.locator(".dr-items li.got").count() == 1
    assert "for Sales invoices" in page.inner_text(".dr-docs")
