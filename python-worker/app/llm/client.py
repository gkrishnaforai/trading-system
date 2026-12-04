"""The LLM door — every litellm.completion call should go through
llm_completion(). Raw SDK defaults are hostile to a worker:
~600s/attempt × silent retries ≈ a wedged provider holding a job
thread ~20min, surfacing only as 'job timed out'.

- timeout:     hard per-attempt cap — narrative legs must degrade
               to `missing`, not stall the job
- num_retries: bounded + jittered via the caller's own try path
- breaker:     an OpenAI outage trips after 3 failures and fails
               fast for 10min instead of every call eating 45s
- config:      admin row > env > default (app.llm.config) — model
               swaps and key rotations take effect without redeploy
- ledger:      terminal failures journal to fetch_failures so the
               admin surface can show WHAT is failing, not just that
"""
from __future__ import annotations

import logging

import litellm
from litellm import completion

from app.llm import config as llm_config
from app.utils.http_resilience import (breaker, log_failure,
                                       ProviderDown)

logger = logging.getLogger(__name__)

# backstop for any call site not yet migrated — better 60s than 600s
litellm.request_timeout = 60


def llm_completion(*, timeout: int = 45, num_retries: int = 2,
                   user_id: Optional[str] = None, byok_only: bool = False,
                   **kw):
    """All LLM calls go through here. Never raw litellm.completion
    in new code (see AGENTS.md).

    user_id marks a user-triggered call — their user_llm_prefs row
    applies: mode 'platform' swaps in their model pick (platform key,
    their spend), mode 'byok' passes their own api_key/base_url
    straight to the provider (their account, never the proxy).

    byok_only refuses the platform fallback entirely — agent research
    runs on the user's own key or fails fast, never on platform
    spend."""
    cfg = llm_config.effective()
    if not cfg["enabled"]:
        raise ProviderDown("llm disabled by admin — all calls gated")
    llm_config.apply_env(cfg)
    from app.llm import byok
    creds = byok.creds(user_id) if user_id else None
    if byok_only and not (creds and creds.get("api_key")):
        raise ProviderDown(
            "agent runs require your own provider key — set one under "
            "BYOK in /settings")
    if creds and creds.get("api_key"):
        # BYOK — the user's own credentials, bypass platform routing
        kw["model"] = creds.get("model") or \
            llm_config.resolve_model(kw.get("model"), cfg)
        kw["api_key"] = creds["api_key"]
        if creds.get("api_base"):
            kw["api_base"] = creds["api_base"]
    else:
        kw["model"] = ((creds or {}).get("model")
                       or llm_config.resolve_model(kw.get("model"), cfg))
        if llm_config.route(cfg) == "proxy":
            # sole credential is a litellm proxy — route through it
            kw["api_base"] = cfg["litellm_proxy_url"]
            if cfg["litellm_master_key"]:
                kw["api_key"] = cfg["litellm_master_key"]
    br = breaker("llm", threshold=3, cooldown=600)
    if not br.allow():
        raise ProviderDown("llm circuit open — failing fast")
    try:
        r = completion(timeout=timeout, num_retries=num_retries, **kw)
        br.success()
        return r
    except Exception as e:
        br.failure()
        log_failure("llm", kw["model"], str(e)[:400])
        raise
