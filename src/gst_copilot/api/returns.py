"""POST /returns/outward: draft GSTR-1 tables and GSTR-3B 3.1/3.2 from a sales register.

The register is processed in memory and never stored, like the reconciliation files
(ADR 0033). Only counts are logged.
"""

import logging
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.session import get_session
from gst_copilot.returns.outward import compile_outward
from gst_copilot.returns.sales import parse_sales
from gst_copilot.workspace.activity import record_activity
from gst_copilot.workspace.deps import ToolUser

log = logging.getLogger("gst_copilot.returns")
router = APIRouter(tags=["returns"])

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20_000
SAMPLE = (
    "row_id,doc_type,doc_no,doc_date,recipient_gstin,recipient_name,place_of_supply,"
    "supply_type,reverse_charge,hsn,uqc,quantity,rate,taxable_value,igst,cgst,sgst,cess,"
    "original_doc_no,cancelled\n"
    "1,invoice,INV-001,2026-11-03,29AABCU9603R1ZM,Acme Traders,29,normal,N,8471,NOS,2,18,"
    "100000,0,9000,9000,0,,N\n"
)


@router.get("/returns/sales-template", response_model=None)
async def sales_template() -> Any:
    from fastapi.responses import Response

    return Response(
        SAMPLE,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="sales_register_template.csv"'},
    )


@router.post("/returns/outward")
async def outward_endpoint(
    sales_register: Annotated[UploadFile, File(description="Your sales register CSV")],
    principal: ToolUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    supplier_state: Annotated[
        str | None,
        Query(pattern=r"^\d{2}$", description="Your state code; taken from the client if set"),
    ] = None,
    b2cl_limit: Annotated[
        Decimal | None, Query(ge=0, description="Rupees; see assumptions")
    ] = None,
    client_id: Annotated[int | None, Query(description="Your firm's client (signed-in)")] = None,
) -> dict[str, Any]:
    state = supplier_state
    if principal is not None and client_id is not None:
        from gst_copilot.api.clients import get_client

        client = await get_client(session, principal, client_id)
        state = state or client.state_code
    if not state:
        raise HTTPException(422, "Give supplier_state (your 2-digit state code) or a client.")

    name = sales_register.filename or "sales register"
    data = await sales_register.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"{name}: larger than 5 MB.")
    try:
        lines = parse_sales(data.decode("utf-8-sig"), name)
    except UnicodeDecodeError:
        raise HTTPException(422, f"{name}: not a UTF-8 CSV file.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not lines:
        raise HTTPException(422, f"{name}: no rows.")
    if len(lines) > MAX_ROWS:
        raise HTTPException(413, f"{name}: over {MAX_ROWS} rows.")

    draft = compile_outward(lines, state, b2cl_limit)
    log.info("outward drafted", extra={"fields": draft.counts})
    if principal is not None:
        await record_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            client_id=client_id,
            kind="returns.outward",
            summary=f"Drafted GSTR-1 and GSTR-3B 3.1 from {len(lines)} sales rows",
            details=draft.counts,
        )
    return {
        "supplier_state": draft.supplier_state,
        "b2cl_limit": f"{draft.b2cl_limit:.2f}",
        "counts": draft.counts,
        "gstr1": {
            "b2b": draft.b2b,
            "b2cl": draft.b2cl,
            "b2cs": draft.b2cs,
            "exports": draft.exports,
            "cdnr": draft.cdnr,
            "cdnur": draft.cdnur,
            "nil_exempt_non_gst": draft.nil_exempt,
            "hsn_b2b": draft.hsn_b2b,
            "hsn_b2c": draft.hsn_b2c,
            "documents": draft.documents,
        },
        "gstr3b": {"table_3_1": draft.table_3_1, "table_3_2": draft.table_3_2},
        "warnings": draft.warnings,
        "assumptions": draft.assumptions,
        "disclaimer": draft.disclaimer,
    }
