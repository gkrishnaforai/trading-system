"""Admin LLM config + probe surface — resolution order, masking,
error classification, and the enabled kill-switch."""
import os
import unittest
from unittest.mock import patch

from app.llm import config as lc
from app.research import llm_health as lh


class TestClassifyError(unittest.TestCase):
    def test_auth(self):
        self.assertEqual(lh.classify_error(
            "AuthenticationError: invalid api key provided"), "auth")
        self.assertEqual(lh.classify_error("401 Unauthorized"), "auth")
        self.assertEqual(lh.classify_error("token expired"), "auth")

    def test_quota(self):
        self.assertEqual(lh.classify_error(
            "insufficient_quota: exceeded your current quota"), "quota")

    def test_rate_limit(self):
        self.assertEqual(lh.classify_error("429 too many requests"),
                         "rate_limit")

    def test_timeout(self):
        self.assertEqual(lh.classify_error("request timed out"),
                         "timeout")

    def test_network(self):
        self.assertEqual(lh.classify_error("connection refused"),
                         "network")

    def test_unknown(self):
        self.assertEqual(lh.classify_error("weird provider state"),
                         "unknown")


class FakeDB:
    """Minimal db stand-in — captures updates, serves the admin row."""
    def __init__(self, row=None):
        self.row = row or {}
        self.updates = []

    def execute_query(self, sql, params=None):
        if "llm_admin_config" in sql:
            return [self.row] if self.row else []
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        if sql.startswith("UPDATE") and "llm_admin_config" in sql:
            for k, v in (params or {}).items():
                self.row["updated_by" if k == "by" else k] = v
        return 1


class TestEffectiveConfig(unittest.TestCase):
    def setUp(self):
        lc.invalidate()
        lc._cache["row"] = None

    def _with_row(self, row):
        fdb = FakeDB(row)
        return patch("app.database.db", fdb), fdb

    def test_env_fallback_when_no_db(self):
        p, _ = self._with_row({})
        with p, patch.dict(os.environ, {"OPENAI_API_KEY": "sk-env-1234"},
                           clear=False):
            lc.invalidate()
            cfg = lc.effective()
        self.assertEqual(cfg["openai_api_key"], "sk-env-1234")
        self.assertEqual(cfg["sources"]["openai_api_key"], "env")
        self.assertEqual(cfg["model"], lc.DEFAULT_MODEL)
        self.assertEqual(cfg["sources"]["model"], "default")

    def test_db_overrides_env(self):
        p, _ = self._with_row(
            {"enabled": True, "model": "claude-sonnet-4-5",
             "openai_api_key": "sk-db-9999"})
        with p, patch.dict(os.environ,
                           {"OPENAI_API_KEY": "sk-env-1234",
                            "LITELLM_MODEL": "gpt-4o"}, clear=False):
            lc.invalidate()
            cfg = lc.effective()
        self.assertEqual(cfg["model"], "claude-sonnet-4-5")
        self.assertEqual(cfg["sources"]["model"], "db")
        self.assertEqual(cfg["openai_api_key"], "sk-db-9999")

    def test_missing_table_degrades_to_env(self):
        class BoomDB:
            def execute_query(self, *a, **k):
                raise Exception("relation llm_admin_config does not exist")
        with patch("app.database.db", BoomDB()):
            lc.invalidate()
            lc._cache["checked_at"] = 0
            cfg = lc.effective()
        self.assertIn("config_read_error", cfg)
        self.assertEqual(cfg["model"], lc.DEFAULT_MODEL)

    def test_resolve_model_swaps_fallback_only(self):
        cfg = {"model": "gpt-4o", "enabled": True}
        self.assertEqual(lc.resolve_model(None, cfg), "gpt-4o")
        self.assertEqual(lc.resolve_model("gpt-4o-mini", cfg), "gpt-4o")
        # an explicit non-default call-site choice is respected
        self.assertEqual(lc.resolve_model("gpt-4.1", cfg), "gpt-4.1")

    def test_masked_view(self):
        cfg = {"model": "gpt-4o", "enabled": True,
               "openai_api_key": "sk-proj-abcdef1234567890",
               "anthropic_api_key": None,
               "litellm_proxy_url": None, "litellm_master_key": None,
               "sources": {"model": "db", "openai_api_key": "db"}}
        v = lc.masked_view(cfg)
        self.assertEqual(v["openai_api_key"], "sk-p…7890")
        self.assertIsNone(v["anthropic_api_key"])
        self.assertNotIn("abcdef", v["openai_api_key"])

    def test_update_tristate(self):
        p, fdb = self._with_row(
            {"enabled": True, "model": "gpt-4o",
             "openai_api_key": "sk-old-1234"})
        with p:
            lc.invalidate()
            lc.update({"model": "gpt-4.1", "openai_api_key": ""},
                      updated_by="admin@test")
        self.assertEqual(fdb.row["model"], "gpt-4.1")
        self.assertIsNone(fdb.row["openai_api_key"])  # '' cleared
        self.assertEqual(fdb.row.get("updated_by"), "admin@test")


class TestRouting(unittest.TestCase):
    """Proxy is honored only as the sole credential — a stale proxy URL
    must not hijack a working direct-key config."""

    def _cfg(self, **kw):
        base = {"enabled": True, "model": "m",
                "openai_api_key": None, "anthropic_api_key": None,
                "litellm_proxy_url": None, "litellm_master_key": None}
        base.update(kw)
        return base

    def test_direct_wins_over_proxy(self):
        c = self._cfg(openai_api_key="sk-x",
                      litellm_proxy_url="http://dead:4000")
        self.assertEqual(lc.route(c), "direct")
        self.assertTrue(lc.configured(c))

    def test_proxy_only_routes_proxy(self):
        c = self._cfg(litellm_proxy_url="http://proxy:4000")
        self.assertEqual(lc.route(c), "proxy")
        self.assertTrue(lc.configured(c))

    def test_none_when_empty(self):
        self.assertEqual(lc.route(self._cfg()), "none")
        self.assertFalse(lc.configured(self._cfg()))

    def test_completion_adds_api_base_when_proxy(self):
        from app.llm.client import llm_completion
        c = self._cfg(litellm_proxy_url="http://proxy:4000",
                      litellm_master_key="sk-master")
        seen = {}
        def fake_completion(**kw):
            seen.update(kw)
            return {"ok": True}
        with patch("app.llm.config.effective", return_value=c), \
             patch("app.llm.client.completion", fake_completion):
            llm_completion(messages=[{"role": "user", "content": "x"}])
        self.assertEqual(seen["api_base"], "http://proxy:4000")
        self.assertEqual(seen["api_key"], "sk-master")

    def test_completion_no_api_base_when_direct(self):
        from app.llm.client import llm_completion
        c = self._cfg(openai_api_key="sk-x",
                      litellm_proxy_url="http://dead:4000")
        seen = {}
        def fake_completion(**kw):
            seen.update(kw)
            return {"ok": True}
        with patch("app.llm.config.effective", return_value=c), \
             patch("app.llm.client.completion", fake_completion):
            llm_completion(messages=[{"role": "user", "content": "x"}])
        self.assertNotIn("api_base", seen)


class TestKillSwitch(unittest.TestCase):
    def test_disabled_gates_completion(self):
        from app.llm.client import llm_completion
        from app.utils.http_resilience import ProviderDown
        with patch("app.llm.config.effective",
                   return_value={"enabled": False, "model": "m",
                                 "openai_api_key": "k",
                                 "anthropic_api_key": None,
                                 "litellm_proxy_url": None,
                                 "litellm_master_key": None}):
            with self.assertRaises(ProviderDown):
                llm_completion(messages=[{"role": "user", "content": "x"}])


class TestProbeStates(unittest.TestCase):
    def test_disabled_probe(self):
        with patch("app.llm.config.effective",
                   return_value={"enabled": False, "model": "m"}):
            r = lh.probe(journal=False)
        self.assertEqual(r["status"], "disabled")
        self.assertEqual(r["error_kind"], "disabled")

    def test_unconfigured_probe(self):
        cfg = {"enabled": True, "model": "m",
               "openai_api_key": None, "anthropic_api_key": None,
               "litellm_proxy_url": None, "litellm_master_key": None}
        with patch("app.llm.config.effective", return_value=cfg):
            r = lh.probe(journal=False)
        self.assertEqual(r["status"], "unconfigured")


if __name__ == "__main__":
    unittest.main()


# ---------- door coverage — nothing bypasses llm_completion ----------

def test_no_raw_litellm_callsites():
    """Every LLM call goes through llm_completion — a raw
    `from litellm import completion` bypasses admin config (model,
    keys, enabled gate), the breaker, the timeout defaults and the
    failure ledger. The only allowed raw litellm imports:
      - app/llm/client.py — the door itself
      - app/research/llm_health.py — the provider probe (diagnoses
        the door's path; needs num_retries=0 / no gate)"""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app"
    allowed = {"llm/client.py", "research/llm_health.py"}
    offenders = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root).as_posix()
        if rel in allowed:
            continue
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if re.search(r"(from|import)\s+litellm", line):
                offenders.append(f"{rel}:{i}")
    assert not offenders, f"raw litellm imports: {offenders}"


def test_no_bare_completion_calls_without_the_door():
    """A bare completion( call is only legal when the name resolves
    to the door (llm_completion aliased) — catches files that call
    completion() without importing it from app.llm.client."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app"
    probe = "research/llm_health.py"
    offenders = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root).as_posix()
        if rel == probe:
            continue
        src = p.read_text()
        if not re.search(r"(?<![_a-zA-Z.])completion\(", src):
            continue
        if "llm_completion" not in src and rel != "llm/client.py":
            offenders.append(rel)
    assert not offenders, \
        f"bare completion() without door import: {offenders}"
