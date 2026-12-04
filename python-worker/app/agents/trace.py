"""Trace hooks — Langfuse-ready, no-op until configured.

Every crew run already journals to agent_runs/agent_run_steps — the
admin timeline never depends on Langfuse. These hooks mirror the
same events into Langfuse WHEN (and only when) it is configured:

    LANGFUSE_PUBLIC_KEY + LANGFUSE_SECRET_KEY set (+ optional
    LANGFUSE_HOST, default cloud) AND `pip install langfuse`

Until then every call is a cheap no-op — the run still gets a
uuid trace_id for cross-referencing. Wiring Langfuse later is a
deps+env change, not a code change.

Single seam, intentionally thin: the engine calls
start_trace/generation/span/end_trace at its four lifecycle points.
"""
from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Optional

logger = logging.getLogger(__name__)

_client = None
_checked = False


def _get_client():
    """Lazy langfuse client — imported on first use so the package is
    an optional dependency, never an import-time requirement."""
    global _client, _checked
    if _checked:
        return _client
    _checked = True
    if not (os.getenv("LANGFUSE_PUBLIC_KEY")
            and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    try:
        from langfuse import Langfuse
        _client = Langfuse()
        logger.info("langfuse tracing enabled")
    except Exception as exc:
        logger.info("langfuse unavailable (%s) — tracing to db only",
                    exc)
    return _client


def start_trace(name: str, meta: Optional[dict] = None) -> dict:
    """Open a trace for one crew run. Always returns a context dict
    with trace_id (uuid) — `lf` carries the live object or None."""
    tid = str(uuid.uuid4())
    lf = None
    c = _get_client()
    if c:
        try:
            lf = c.trace(name=name, metadata=meta or {})
            tid = lf.id
        except Exception as exc:
            logger.warning("langfuse trace failed: %s", exc)
    return {"id": tid, "lf": lf}


def generation(trace: dict, name: str, model: str,
               input_text: str, output_text: str,
               usage: Optional[dict] = None,
               **fields: Any) -> None:
    """One LLM call span."""
    lf = (trace or {}).get("lf")
    if not lf:
        return
    try:
        lf.generation(name=name, model=model,
                      input=input_text[:8000],
                      output=(output_text or "")[:8000],
                      usage=usage or None,
                      metadata={k: v for k, v in fields.items()
                                if v is not None})
    except Exception as exc:
        logger.debug("langfuse generation span: %s", exc)


def span(trace: dict, name: str, **fields: Any) -> None:
    """One non-LLM span (tool call, step boundary)."""
    lf = (trace or {}).get("lf")
    if not lf:
        return
    try:
        lf.span(name=name, metadata={k: v for k, v in fields.items()
                                     if v is not None})
    except Exception as exc:
        logger.debug("langfuse span: %s", exc)


def end_trace(trace: dict, status: str,
              meta: Optional[dict] = None) -> None:
    lf = (trace or {}).get("lf")
    if not lf:
        return
    try:
        lf.update(status_message=status, metadata=meta or {})
    except Exception:
        pass
    c = _client
    if c:
        try:
            c.flush()
        except Exception:
            pass
