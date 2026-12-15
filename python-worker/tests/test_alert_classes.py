"""alert classes — the seat entitlement: role ceiling intersected
with the admin-assigned per-user list. An override narrows, never
widens; NULL inherits."""
from app import access


class FakeDB:
    def __init__(self, perms=None, user_classes=None):
        self.perms = perms or {}
        self.user_classes = user_classes

    def execute_query(self, sql, params=None):
        if "FROM roles" in sql:
            return [{"permissions": self.perms}] if self.perms else []
        if "FROM users" in sql:
            return [{"alert_classes": self.user_classes}]
        return []


def test_role_ceiling_when_no_user_row():
    db = FakeDB(perms={"alert_classes": ["recruiting", "b2b_sales"]})
    got = access.alert_classes_for(db, "u1", "business")
    assert got == ["recruiting", "b2b_sales"]


def test_null_override_inherits_ceiling():
    db = FakeDB(
        perms={"alert_classes": ["recruiting", "investor"]},
        user_classes=None)
    assert access.alert_classes_for(db, "u1", "business") == \
        ["recruiting", "investor"]


def test_override_narrows_within_ceiling():
    db = FakeDB(
        perms={"alert_classes": ["recruiting", "b2b_sales",
                                 "investor"]},
        user_classes=["recruiting"])
    assert access.alert_classes_for(db, "u1", "business") == \
        ["recruiting"]


def test_override_cannot_widen_past_ceiling():
    """Admin assigns 'equity' to a business seat — the role ceiling
    drops it silently rather than leaking the investor feed."""
    db = FakeDB(
        perms={"alert_classes": ["recruiting"]},
        user_classes=["recruiting", "equity"])
    assert access.alert_classes_for(db, "u1", "business") == \
        ["recruiting"]


def test_unknown_classes_filtered():
    db = FakeDB(perms={"alert_classes": ["recruiting", "bogus"]})
    assert access.alert_classes_for(db, "u1", "business") == \
        ["recruiting"]


def test_no_user_no_override_returns_ceiling():
    db = FakeDB(perms={"alert_classes": ["equity"]})
    assert access.alert_classes_for(db, None, "basic") == ["equity"]
