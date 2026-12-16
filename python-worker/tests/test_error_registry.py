"""error_registry — the mistake ledger.

Pinned behaviours:
  A. normalization collapses volatile tokens — the same mistake on
     different params is ONE class
  B. remediated + recurrence → auto-reopen + regressed++ (the
     'structural fix' wasn't structural)
  C. 'remediated' without a remediation reference is refused — the
     link is the contract
"""
from app.observability import error_registry as ER


class FakeDB:
    def __init__(self):
        self.rows = {}          # signature -> row

    def execute_update(self, sql, params=None):
        p = params or {}
        if "INSERT INTO error_signatures" in sql:
            sig = p["s"]
            if sig in self.rows:
                r = self.rows[sig]
                r["occurrences"] += 1
                if r["status"] == "remediated":
                    r["regressed"] += 1
                    r["status"] = "open"
            else:
                self.rows[sig] = {"signature": sig, "job": p["j"],
                                  "error_class": p["c"],
                                  "sample": p["e"],
                                  "occurrences": 1, "status": "open",
                                  "regressed": 0}
            return 1
        if "UPDATE error_signatures" in sql:
            if p["s"] not in self.rows:
                return 0
            self.rows[p["s"]].update(status=p["st"],
                                     remediation=p["r"])
            return 1
        return 0

    def execute_query(self, sql, params=None):
        return []


def _db(monkeypatch):
    f = FakeDB()

    class _Mod:
        db = f
    import sys, types
    monkeypatch.setitem(sys.modules, "app.database",
                        types.SimpleNamespace(db=f))
    return f


def test_normalize_collapses_params():
    a = ER.signature("job", "KeyError: 'AAPL' at row 42")
    b = ER.signature("job", "KeyError: 'MSFT' at row 1337")
    assert a == b                       # same class, different params
    assert ER.signature("job", "KeyError: 'AAPL'") != \
        ER.signature("other", "KeyError: 'AAPL'")   # per-job scope
    assert ER._klass("HTTPTimeoutError: read timed out") == \
        "HTTPTimeoutError"


def test_remediated_recurrence_reopens(monkeypatch):
    f = _db(monkeypatch)
    ER.record("job", "ValueError: bad flag")
    sig = ER.signature("job", "ValueError: bad flag")
    assert f.rows[sig]["occurrences"] == 1
    ER.record("job", "ValueError: bad flag")
    assert f.rows[sig]["occurrences"] == 2
    assert ER.set_status(sig, "remediated", "test_x / commit abc")
    ER.record("job", "ValueError: bad flag")       # regression
    assert f.rows[sig]["status"] == "open"
    assert f.rows[sig]["regressed"] == 1


def test_remediated_requires_reference(monkeypatch):
    f = _db(monkeypatch)
    ER.record("job", "TypeError: x")
    sig = ER.signature("job", "TypeError: x")
    assert not ER.set_status(sig, "remediated")     # refused — band-aid
    assert not ER.set_status(sig, "remediated", "  ")
    assert not ER.set_status(sig, "bogus", "ref")
    assert not ER.set_status("nosuch", "ignored")
    assert ER.set_status(sig, "ignored")
    assert f.rows[sig]["status"] == "ignored"
