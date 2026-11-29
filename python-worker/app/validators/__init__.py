"""Validation registry — run() is the single seam every validation
flows through. New validator = one fn + @register."""
from app.validators.registry import (  # noqa: F401
    VALIDATORS, Finding, open_findings, register, run, run_all,
)
