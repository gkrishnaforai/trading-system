"""Validation admin + feedback intake API.

Two routers, one file:

  router (mount /admin) — validation catalog, run history, findings,
    run kicks, feedback inbox read. Internal endpoints like every
    /admin surface: go-api proxies them without forwarding
    Authorization, and the /admin page gates at the role layer.

  feedback_router (mount /api/v1/board) — the surfaces that carry
    Depends(auth): POST /feedback (any authed user) and
    PATCH /feedback/{id} (admin triage — Bearer arrives via the
    /api/admin catch-all, which role-gates then forwards the token).
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.utils.auth import get_admin_user, get_current_user

router = APIRouter(tags=["validation"])
feedback_router = APIRouter(tags=["feedback"])

_TITLE_MAX = 200
_BODY_MAX = 4000


class ValidationRunRequest(BaseModel):
    validator: str = Field(min_length=1, max_length=60)
    scope: Optional[dict] = None
    repair: bool = False


class FeedbackSubmit(BaseModel):
    kind: str = Field(pattern="^(bug|feedback|feature)$")
    title: str = Field(min_length=3, max_length=_TITLE_MAX)
    body: Optional[str] = Field(default=None, max_length=_BODY_MAX)
    page_url: Optional[str] = Field(default=None, max_length=500)
    context: Optional[dict] = None


class FeedbackPatch(BaseModel):
    status: Optional[str] = Field(
        default=None,
        pattern="^(new|triaged|planned|done|wontfix)$")
    admin_note: Optional[str] = Field(default=None, max_length=2000)


# -- validation surface (internal, go-api-proxied) -----------------------------

@router.get("/validation/validators")
async def list_validators():
    """Registry catalog + each validator's latest outcome.

    last_run = latest COMPLETED run — an in-flight or crashed attempt
    must not mask the last real verdict. latest_attempt = the newest
    row any-status, so the console can surface 'running'/'failed'
    honestly instead of rendering an in-flight row as 'never run'."""
    from app import validators
    from app.database import db
    latest = await asyncio.to_thread(db.execute_query,
        "SELECT DISTINCT ON (validator) validator, outcome, status,"
        " findings_n, checks_run, started_at, run_id, scope_type"
        " FROM validation_runs WHERE status='completed'"
        " ORDER BY validator, started_at DESC")
    attempts = await asyncio.to_thread(db.execute_query,
        "SELECT DISTINCT ON (validator) validator, status, outcome,"
        " started_at, run_id, scope_type"
        " FROM validation_runs ORDER BY validator, started_at DESC")
    last = {r["validator"]: r for r in latest}
    attempt = {r["validator"]: r for r in attempts}
    return {"validators": [
        {"name": name, "label": label,
         "last_run": last.get(name),
         "latest_attempt": attempt.get(name)}
        for name, (label, _fn) in validators.VALIDATORS.items()]}


@router.get("/service-catalog")
async def service_catalog():
    """Full app/services inventory — the DRY-check table.

    One row per service module: purpose (docstring), live consumers,
    write-tables with existence flags, and a status (live / blocked /
    unwired / planned). Check this before building any new service —
    'planned' rows are the future-implementation base."""
    from app.database import db
    from app.service_catalog import catalog
    rows = await asyncio.to_thread(catalog, db)
    return {"services": rows}


@router.get("/validation/sec-fmp-compare")
async def sec_fmp_compare(symbol: str = "", limit: int = 10):
    """SEC-resolved vs FMP-journal side-by-side for one symbol — the
    admin cutover-testing surface. Every cell is scored by
    compare_period, the identical comparator the nightly
    sec-fmp-parity gate uses, so what the page shows IS what the
    gate measured."""
    from app.database import db
    from app.validators.sec_fmp_parity import (
        FIELD_SPECS, compare_period, load_parity_rows)
    sym = (symbol or "").strip().upper()
    syms = await asyncio.to_thread(
        db.execute_query,
        "SELECT DISTINCT symbol FROM income_statements"
        " WHERE data_source='sec_edgar' ORDER BY symbol")
    out: dict[str, Any] = {
        "symbol": sym,
        "symbols": [r["symbol"] for r in syms],
        "statements": [
            {"table": t,
             "fields": [s.sec_col for s in FIELD_SPECS
                        if s.table == t]}
            for t in ("income", "balance", "cashflow")],
    }
    if not sym:
        return out
    sec, fmp_by_pe = await asyncio.to_thread(load_parity_rows, db, sym)
    periods = sorted(set().union(*[set(t) for t in sec.values()])
                     & set(fmp_by_pe), reverse=True)[:limit]
    cells: dict[str, dict] = {}
    summary: dict[str, int] = {}
    for pe in periods:
        bundle = {k: t.get(pe) or {} for k, t in sec.items()}
        for c in compare_period(sym, pe, bundle,
                                fmp_by_pe.get(pe) or {}):
            summary[c["status"]] = summary.get(c["status"], 0) + 1
            cells.setdefault(c["field"], {})[pe] = {
                "status": c["status"], "sec": c["sec"],
                "fmp": c["fmp"], "diff_pct": c.get("diff_pct")}
    out.update({"periods": periods, "cells": cells,
                "summary": summary})
    return out


@router.get("/validation/runs")
async def validation_runs(validator: Optional[str] = None,
                          limit: int = 50):
    """Run history — newest first. The console's run ledger."""
    from app.database import db
    limit = max(1, min(limit, 200))
    if validator:
        rows = db.execute_query(
            "SELECT * FROM validation_runs WHERE validator=:v"
            " ORDER BY started_at DESC LIMIT :n",
            {"v": validator, "n": limit})
    else:
        rows = db.execute_query(
            "SELECT * FROM validation_runs ORDER BY started_at DESC"
            " LIMIT :n", {"n": limit})
    return {"runs": rows}


@router.get("/quarter-briefs")
async def quarter_briefs(symbols: Optional[str] = None,
                         limit: int = 50):
    """Latest AI quarterly briefs — newest version per (symbol,
    period). The admin AI-summary console's result ledger."""
    from app.database import db
    limit = max(1, min(limit, 200))
    sql = ("SELECT symbol, period_end, version, brief, model,"
           " status, dropped_claims, created_at"
           " FROM quarter_briefs")
    params: dict = {"n": limit}
    if symbols:
        syms = [x.strip().upper() for x in symbols.split(",")
                if x.strip()]
        sql += " WHERE symbol = ANY(:syms)"
        params["syms"] = syms
    sql += " ORDER BY created_at DESC LIMIT :n"
    return {"briefs": db.execute_query(sql, params)}


@router.get("/validation/findings")
async def validation_findings(open_only: bool = False,
                              run_id: Optional[str] = None,
                              validator: Optional[str] = None,
                              limit: int = 500):
    """Findings — ?open_only=1 is the derived open-issues view
    (unresolved fingerprints), ?run_id drills into one run."""
    from app.database import db
    from app.validators import registry as reg
    limit = max(1, min(limit, 2000))
    if open_only:
        rows = await asyncio.to_thread(
            reg.open_findings, db, validator, limit)
        return {"findings": rows, "view": "open"}
    sql = "SELECT * FROM validation_findings WHERE 1=1"
    params: dict[str, Any] = {"n": limit}
    if run_id:
        sql += " AND run_id = :rid"
        params["rid"] = run_id
    if validator:
        sql += " AND validator = :v"
        params["v"] = validator
    sql += " ORDER BY created_at DESC LIMIT :n"
    rows = db.execute_query(sql, params)
    return {"findings": rows}


@router.post("/validation/run")
async def validation_run(req: ValidationRunRequest):
    """Kick a validator — rides the same dispatch seam as every job,
    so a run lands on a stream worker when attached. repair=false is
    the contract: validation is read-only unless asked."""
    from app import validators
    from app.api.board_api import JOBS, dispatch_named_job
    if req.validator != "all" and req.validator \
            not in validators.VALIDATORS:
        raise HTTPException(
            404, f"unknown validator '{req.validator}' — "
                 f"one of {sorted(validators.VALIDATORS)} or 'all'")
    job = ("validate-all" if req.validator == "all"
           else f"validate-{req.validator}")
    if job not in JOBS:
        raise HTTPException(404, f"job '{job}' not registered")
    params: dict[str, Any] = {}
    if req.scope:
        params["scope"] = req.scope
    if req.repair:
        params["repair"] = True
    status = await dispatch_named_job(job, params or None,
                                      triggered_by="manual")
    return {"status": status, "job": job,
            "validator": req.validator}


@router.get("/feedback")
async def feedback_list(status: Optional[str] = None,
                        limit: int = 100):
    """Feedback inbox — internal read, go-api-proxied for /admin."""
    from app.database import db
    limit = max(1, min(limit, 500))
    if status:
        rows = db.execute_query(
            "SELECT * FROM feedback_items WHERE status=:s"
            " ORDER BY created_at DESC LIMIT :n",
            {"s": status, "n": limit})
    else:
        rows = db.execute_query(
            "SELECT * FROM feedback_items"
            " ORDER BY created_at DESC LIMIT :n", {"n": limit})
    return {"items": rows}


@router.get("/customization-requests")
async def customization_requests_list(status: Optional[str] = None,
                                      limit: int = 100):
    """'Build your own intelligence' intake — internal read for the
    /admin desk, go-api-proxied like the feedback inbox."""
    from app.database import db
    limit = max(1, min(limit, 500))
    if status:
        rows = db.execute_query(
            "SELECT * FROM customization_requests WHERE status=:s"
            " ORDER BY created_at DESC LIMIT :n",
            {"s": status, "n": limit})
    else:
        rows = db.execute_query(
            "SELECT * FROM customization_requests"
            " ORDER BY created_at DESC LIMIT :n", {"n": limit})
    return {"items": rows}


# -- feedback (board-mounted — Bearer actually reaches here) --------------------

@feedback_router.post("/feedback")
async def feedback_submit(req: FeedbackSubmit,
                          user: dict = Depends(get_current_user)):
    """Submit-only intake — bugs, feedback, feature requests. Stored,
    triaged on /admin; the user gets a receipt, not a tracker."""
    from app.database import db
    db.execute_update(
        "INSERT INTO feedback_items (user_id, kind, title, body,"
        " page_url, context) VALUES (:u,:k,:t,:b,:p,"
        " CAST(:c AS jsonb))",
        {"u": user.get("id"), "k": req.kind, "t": req.title,
         "b": req.body, "p": req.page_url,
         "c": json.dumps(req.context or {}, default=str)})
    return {"received": True}


@feedback_router.patch("/feedback/{item_id}")
async def feedback_patch(item_id: int, req: FeedbackPatch,
                         user: dict = Depends(get_admin_user)):
    from app.database import db
    if req.status is None and req.admin_note is None:
        raise HTTPException(400, "nothing to update")
    sets, params = [], {"id": item_id}
    if req.status is not None:
        sets.append("status=:st")
        params["st"] = req.status
    if req.admin_note is not None:
        sets.append("admin_note=:n")
        params["n"] = req.admin_note
    sets.append("updated_at=now()")
    db.execute_update(
        f"UPDATE feedback_items SET {','.join(sets)} WHERE id=:id",
        params)
    row = db.execute_query(
        "SELECT * FROM feedback_items WHERE id=:id", {"id": item_id})
    if not row:
        raise HTTPException(404, "feedback item not found")
    return {"item": row[0]}
