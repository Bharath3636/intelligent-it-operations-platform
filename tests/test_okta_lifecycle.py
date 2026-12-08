import pytest
from contextlib import closing

from database import initialize_database, get_connection
from okta_lifecycle import (
    onboard_employee,
    move_employee,
    offboard_employee
)


@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)
    return db_path


@pytest.fixture
def employee(test_db):
    return onboard_employee(
        "Alex Morgan",
        "alex.morgan@example.com",
        "Engineering",
        "Software Engineer",
        db_path=test_db
    )


def test_onboarding(employee):
    assert employee["status"] == "Active"
    assert employee["applications_provisioned"] == 4


def test_duplicate_onboarding(test_db, employee):
    result = onboard_employee(
        "Alex Morgan",
        "alex.morgan@example.com",
        "Engineering",
        "Software Engineer",
        db_path=test_db
    )

    assert result["status"] == "Already exists"

    with closing(get_connection(test_db)) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM employees"
        ).fetchone()[0]

    assert count == 1


def test_application_provisioning(test_db, employee):
    with closing(get_connection(test_db)) as conn:
        records = conn.execute("""
            SELECT application FROM access_permissions
            WHERE employee_id = ? AND status = 'Active'
        """, (employee["employee_id"],)).fetchall()

    applications = {row["application"] for row in records}

    assert applications == {
        "Okta", "Slack", "GitHub", "Jira"
    }


def test_employee_transfer(test_db, employee, approve_operation):
    result = move_employee(employee['email'], 'Finance', 'Financial Analyst', db_path=test_db, approval_id=approve_operation('EMPLOYEE_TRANSFER', employee['email'], {'email': employee['email'], 'new_department': 'Finance', 'new_role': 'Financial Analyst'}, test_db))
    assert result['new_department'] == 'Finance'
    assert result['status'] == 'Transfer completed'
    assert result['access_granted'] == ['Finance Portal']
    assert result['access_revoked'] == ['GitHub', 'Jira']
    assert result['access_retained'] == ['Okta', 'Slack']


def test_transfer_permissions(test_db, employee, approve_operation):
    move_employee(employee['email'], 'Finance', 'Financial Analyst', db_path=test_db, approval_id=approve_operation('EMPLOYEE_TRANSFER', employee['email'], {'email': employee['email'], 'new_department': 'Finance', 'new_role': 'Financial Analyst'}, test_db))
    with closing(get_connection(test_db)) as conn:
        records = conn.execute("\n            SELECT application FROM access_permissions\n            WHERE employee_id = ? AND status = 'Active'\n        ", (employee['employee_id'],)).fetchall()
    assert {row['application'] for row in records} == {'Okta', 'Slack', 'Finance Portal'}


def test_offboarding(test_db, employee, approve_operation):
    result = offboard_employee(employee['email'], db_path=test_db, approval_id=approve_operation('EMPLOYEE_OFFBOARDING', employee['email'], {'email': employee['email']}, test_db))
    assert result['status'] == 'Offboarded'
    assert result['total_revoked'] == 4


def test_zero_active_permissions(test_db, employee, approve_operation):
    offboard_employee(employee['email'], db_path=test_db, approval_id=approve_operation('EMPLOYEE_OFFBOARDING', employee['email'], {'email': employee['email']}, test_db))
    with closing(get_connection(test_db)) as conn:
        count = conn.execute("\n            SELECT COUNT(*) FROM access_permissions\n            WHERE employee_id = ? AND status = 'Active'\n        ", (employee['employee_id'],)).fetchone()[0]
    assert count == 0


def test_duplicate_offboarding(test_db, employee, approve_operation):
    offboard_employee(employee['email'], db_path=test_db, approval_id=approve_operation('EMPLOYEE_OFFBOARDING', employee['email'], {'email': employee['email']}, test_db))
    result = offboard_employee(employee['email'], db_path=test_db)
    assert result['status'] == 'Already offboarded'
    assert result['access_revoked'] == []


def test_transfer_offboarded_employee(test_db, employee, approve_operation):
    offboard_employee(employee['email'], db_path=test_db, approval_id=approve_operation('EMPLOYEE_OFFBOARDING', employee['email'], {'email': employee['email']}, test_db))
    with pytest.raises(ValueError):
        move_employee(employee['email'], 'Finance', 'Financial Analyst', db_path=test_db)


def test_unknown_employee(test_db):
    with pytest.raises(ValueError):
        offboard_employee(
            "unknown@example.com",
            db_path=test_db
        )


def test_invalid_department(test_db):
    with pytest.raises(ValueError):
        onboard_employee(
            "Alex Morgan",
            "alex@example.com",
            "Unknown",
            "Analyst",
            db_path=test_db
        )


def test_invalid_email(test_db):
    with pytest.raises(ValueError):
        onboard_employee(
            "Alex Morgan",
            "invalid-email",
            "Engineering",
            "Engineer",
            db_path=test_db
        )


def test_lifecycle_audit_logging(test_db, employee, approve_operation):
    move_employee(employee['email'], 'Finance', 'Financial Analyst', db_path=test_db, approval_id=approve_operation('EMPLOYEE_TRANSFER', employee['email'], {'email': employee['email'], 'new_department': 'Finance', 'new_role': 'Financial Analyst'}, test_db))
    offboard_employee(employee['email'], db_path=test_db, approval_id=approve_operation('EMPLOYEE_OFFBOARDING', employee['email'], {'email': employee['email']}, test_db))
    with closing(get_connection(test_db)) as conn:
        records = conn.execute("SELECT action FROM audit_logs WHERE actor = 'Okta Lifecycle Engine' ORDER BY id").fetchall()
    assert [row['action'] for row in records] == ['EMPLOYEE_ONBOARDING', 'EMPLOYEE_TRANSFER', 'EMPLOYEE_OFFBOARDING']
