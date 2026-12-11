"""Tenant of a request, from the X-Tenant-ID header (M7, ADR 0030).

A tenant is one business or accounting firm. Everything the API stores (ask logs,
feedback, the audit trail) carries the tenant, and reads are filtered by it, so one
tenant never sees or changes another's records.

The header is trusted as given: in production an authenticating gateway sets it from
the caller's token and strips any value the client sent. This module only checks its
shape, so it can be used safely in SQL, logs and hash input.
"""

import re
from typing import Annotated

from fastapi import Header, HTTPException, status

from gst_copilot.config import get_settings

TENANT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


def normalise(value: str | None) -> str:
    """Lower-case, trimmed tenant id; the default tenant when empty. ValueError if bad."""
    tenant = (value or "").strip().lower() or get_settings().default_tenant
    if not TENANT_RE.fullmatch(tenant):
        raise ValueError(
            "X-Tenant-ID must be 1-63 characters: letters, digits, '-' or '_', "
            "starting with a letter or digit."
        )
    return tenant


async def get_tenant(
    x_tenant_id: Annotated[str | None, Header(description="Tenant (business) id")] = None,
) -> str:
    """FastAPI dependency: the request's tenant, or 400 if the header is malformed."""
    try:
        return normalise(x_tenant_id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
