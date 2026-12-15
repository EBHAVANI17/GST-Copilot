"""Shared test setup.

The GST tool tests (ask, reconcile, check-invoice...) predate accounts and call the API
anonymously, so the suite runs with AUTH_REQUIRED=false. Workspace tests switch it on.
"""

import os

os.environ.setdefault("AUTH_REQUIRED", "false")

os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
