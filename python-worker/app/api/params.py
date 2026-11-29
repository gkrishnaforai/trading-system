"""Shared request-param validators — one symbol regex so a tightening
later is a single edit. SymPath for {sym}/{symbol} route segments,
SymQ/SymQOpt for query params, SymBody/SymBodyOpt for pydantic bodies.
The charset covers equities/ETFs/ADRs (BRK.B, BF-B), index tickers
(^GSPC) and futures-style =F symbols; it excludes everything SQL or
shell would ever care about. Bound params remain the real injection
defense — this is early rejection of garbage at the edge."""
from typing import Annotated, Optional

from fastapi import Path, Query
from pydantic import Field

SYM_RE = r"^[A-Za-z0-9.\-^=]{1,15}$"

SymPath = Annotated[str, Path(pattern=SYM_RE)]
SymQ = Annotated[str, Query(pattern=SYM_RE)]
SymQOpt = Annotated[Optional[str], Query(pattern=SYM_RE)]
SymBody = Annotated[str, Field(pattern=SYM_RE)]
SymBodyOpt = Annotated[Optional[str], Field(default=None, pattern=SYM_RE)]
