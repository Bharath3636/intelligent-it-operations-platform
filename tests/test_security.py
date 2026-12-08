import pytest
from contextlib import closing

from database import initialize_database, get_connection
from security import (
    request_approval,
    decide_approval,
    consume_approval
)


@pytest.fixture
def test_db(tmp_path):
    db = tmp_path / "test.db"
    initialize_database(db)
    return db


@pytest.fixture
def pending_approval(test_db):
    return request_approval(
        "EXECUTE_MIGRATION",
        "Device #1",
        "engineer@example.com",
        "Pilot migration",
        payload={"device_id": 1},
        db_path=test_db
    )


@pytest.fixture
def approved_request(test_db, pending_approval):
    decide_approval(
        pending_approval["approval_id"],
        "manager@example.com",
        "Approved",
        db_path=test_db
    )

    return pending_approval["approval_id"]


def test_approval_creation(pending_approval):
    assert pending_approval["status"] == "Pending"
    assert pending_approval["approval_id"] == 1


def test_approval_decision(test_db, pending_approval):
    result = decide_approval(
        pending_approval["approval_id"],
        "manager@example.com",
        "Approved",
        db_path=test_db
    )

    assert result["status"] == "Approved"


def test_self_approval_prevention(test_db, pending_approval):
    with pytest.raises(ValueError, match="Self-approval"):
        decide_approval(
            pending_approval["approval_id"],
            "engineer@example.com",
            "Approved",
            db_path=test_db
        )


def test_rejection(test_db, pending_approval):
    result = decide_approval(
        pending_approval["approval_id"],
        "manager@example.com",
        "Rejected",
        "Security requirements not satisfied",
        db_path=test_db
    )

    assert result["status"] == "Rejected"


def test_missing_rejection_reason(test_db, pending_approval):
    with pytest.raises(ValueError, match="Rejection reason"):
        decide_approval(
            pending_approval["approval_id"],
            "manager@example.com",
            "Rejected",
            db_path=test_db
        )


def test_approval_consumption(test_db, approved_request):
    with closing(get_connection(test_db)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            result = consume_approval(
                conn,
                approved_request,
                "EXECUTE_MIGRATION",
                "Device #1",
                {"device_id": 1}
            )

    assert result["status"] == "Executed"


def test_approval_reuse(test_db, approved_request):
    with closing(get_connection(test_db)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            consume_approval(
                conn,
                approved_request,
                "EXECUTE_MIGRATION",
                "Device #1",
                {"device_id": 1}
            )

        with pytest.raises(ValueError, match="Executed"):
            with conn:
                conn.execute("BEGIN IMMEDIATE")

                consume_approval(
                    conn,
                    approved_request,
                    "EXECUTE_MIGRATION",
                    "Device #1",
                    {"device_id": 1}
                )


@pytest.mark.parametrize(
    "action,resource,payload,error", [
        (
            "EMPLOYEE_OFFBOARDING",
            "Device #1",
            {"device_id": 1},
            "Approval action mismatch"
        ),
        (
            "EXECUTE_MIGRATION",
            "Device #2",
            {"device_id": 1},
            "Approval resource mismatch"
        ),
        (
            "EXECUTE_MIGRATION",
            "Device #1",
            {"device_id": 2},
            "Approval payload mismatch"
        )
    ]
)
def test_approval_mismatch(
    test_db, approved_request,
    action, resource, payload, error
):
    with closing(get_connection(test_db)) as conn:
        with pytest.raises(ValueError, match=error):
            with conn:
                conn.execute("BEGIN IMMEDIATE")

                consume_approval(
                    conn,
                    approved_request,
                    action,
                    resource,
                    payload
                )


def test_missing_approval(test_db):
    with closing(get_connection(test_db)) as conn:
        with pytest.raises(
            ValueError, match="Valid approval is required"
        ):
            with conn:
                conn.execute("BEGIN IMMEDIATE")

                consume_approval(
                    conn,
                    None,
                    "EXECUTE_MIGRATION",
                    "Device #1",
                    {"device_id": 1}
                )


def test_pending_approval_blocked(test_db, pending_approval):
    with closing(get_connection(test_db)) as conn:
        with pytest.raises(ValueError, match="Pending"):
            with conn:
                conn.execute("BEGIN IMMEDIATE")

                consume_approval(
                    conn,
                    pending_approval["approval_id"],
                    "EXECUTE_MIGRATION",
                    "Device #1",
                    {"device_id": 1}
                )


def test_transaction_rollback(test_db, approved_request):
    with closing(get_connection(test_db)) as conn:
        with pytest.raises(RuntimeError):
            with conn:
                conn.execute("BEGIN IMMEDIATE")

                consume_approval(
                    conn,
                    approved_request,
                    "EXECUTE_MIGRATION",
                    "Device #1",
                    {"device_id": 1}
                )

                raise RuntimeError("Simulated failure")

        status = conn.execute(
            "SELECT status FROM approvals WHERE id = ?",
            (approved_request,)
        ).fetchone()[0]

    assert status == "Approved"


def test_security_audit_logging(test_db, approved_request):
    with closing(get_connection(test_db)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            consume_approval(
                conn,
                approved_request,
                "EXECUTE_MIGRATION",
                "Device #1",
                {"device_id": 1}
            )

        records = conn.execute("""
            SELECT action FROM audit_logs ORDER BY id
        """).fetchall()

    assert [row["action"] for row in records] == [
        "REQUEST_APPROVAL",
        "APPROVAL_DECISION",
        "CONSUME_APPROVAL"
    ]