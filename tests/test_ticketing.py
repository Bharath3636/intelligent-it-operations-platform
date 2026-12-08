import pytest
from contextlib import closing

from database import initialize_database, get_connection
from ticketing import (
    classify_ticket,
    determine_priority,
    create_ticket
)


@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)
    return db_path


@pytest.mark.parametrize("title,description,expected", [
    ("Okta login issue", "Cannot login", "Identity"),
    ("Network outage", "Internet unavailable", "Network"),
    ("MacBook issue", "Laptop encryption failed", "Endpoint"),
    ("Google Workspace", "Additional license", "SaaS"),
    ("Employee offboarding", "Employee termination", "Employee Lifecycle"),
    ("Monitor issue", "Screen flickering", "General IT")
])
def test_classification(title, description, expected):
    category, team = classify_ticket(title, description)
    assert category == expected


@pytest.mark.parametrize("description,expected", [
    ("Company-wide outage", "Critical"),
    ("Employee locked out", "High"),
    ("Application is slow", "Medium"),
    ("Request additional license", "Low")
])
def test_priority(description, expected):
    assert determine_priority("IT issue", description) == expected


def test_ticket_creation(test_db):
    ticket = create_ticket(
        "Okta login issue",
        "Employee cannot login",
        db_path=test_db
    )

    assert ticket["ticket_id"] == 1
    assert ticket["category"] == "Identity"
    assert ticket["priority"] == "High"
    assert ticket["status"] == "Open"
    assert ticket["assigned_team"] == "Identity & Access Management"


def test_database_persistence(test_db):
    ticket = create_ticket(
        "Network outage",
        "Company-wide internet outage",
        db_path=test_db
    )

    with closing(get_connection(test_db)) as conn:
        record = conn.execute(
            "SELECT * FROM tickets WHERE id = ?",
            (ticket["ticket_id"],)
        ).fetchone()

    assert record is not None
    assert record["category"] == "Network"
    assert record["priority"] == "Critical"


def test_audit_logging(test_db):
    create_ticket(
        "MacBook issue",
        "Laptop encryption failed",
        db_path=test_db
    )

    with closing(get_connection(test_db)) as conn:
        record = conn.execute(
            "SELECT * FROM audit_logs"
        ).fetchone()

    assert record is not None
    assert record["action"] == "CREATE_TICKET"
    assert record["status"] == "Success"


@pytest.mark.parametrize("title,description", [
    ("", "Valid description"),
    ("Valid title", ""),
    ("   ", "Valid description")
])
def test_invalid_input(test_db, title, description):
    with pytest.raises(ValueError):
        create_ticket(
            title,
            description,
            db_path=test_db
        )