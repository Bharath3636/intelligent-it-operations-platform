import pytest
from contextlib import closing

from database import initialize_database, get_connection
from okta_lifecycle import (
    onboard_employee,
    move_employee,
    offboard_employee
)
from google_workspace import provision_workspace


@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)
    return db_path


@pytest.fixture
def employee(test_db):
    return onboard_employee(
        "Alex Morgan",
        "alex@example.com",
        "Engineering",
        "Engineer",
        db_path=test_db
    )


def test_workspace_provisioning(test_db, employee):
    result = provision_workspace(
        employee["email"], db_path=test_db
    )

    assert result["status"] == "Provisioned"
    assert result["workspace_account"] == "Active"
    assert result["resources_provisioned"] == 3


def test_group_assignment(test_db, employee):
    result = provision_workspace(
        employee["email"], db_path=test_db
    )

    assert set(result["groups"]) == {
        "all-employees@example.com",
        "engineering@example.com"
    }


def test_duplicate_provisioning(test_db, employee):
    provision_workspace(employee["email"], db_path=test_db)

    result = provision_workspace(
        employee["email"], db_path=test_db
    )

    assert result["status"] == "Already provisioned"
    assert result["resources_provisioned"] == 0


def test_total_active_permissions(test_db, employee):
    provision_workspace(employee["email"], db_path=test_db)

    with closing(get_connection(test_db)) as conn:
        count = conn.execute("""
            SELECT COUNT(*) FROM access_permissions
            WHERE employee_id = ? AND status = 'Active'
        """, (employee["employee_id"],)).fetchone()[0]

    assert count == 7


def test_department_transfer(test_db, employee, approve_operation):
    provision_workspace(employee['email'], db_path=test_db)
    result = move_employee(employee['email'], 'Finance', 'Analyst', db_path=test_db, approval_id=approve_operation('EMPLOYEE_TRANSFER', employee['email'], {'email': employee['email'], 'new_department': 'Finance', 'new_role': 'Analyst'}, test_db))
    assert 'Google Group: finance@example.com' in result['access_granted']
    assert 'Google Group: engineering@example.com' in result['access_revoked']
    assert 'Google Workspace' in result['access_retained']


def test_transfer_database_permissions(test_db, employee, approve_operation):
    provision_workspace(employee['email'], db_path=test_db)
    move_employee(employee['email'], 'Finance', 'Analyst', db_path=test_db, approval_id=approve_operation('EMPLOYEE_TRANSFER', employee['email'], {'email': employee['email'], 'new_department': 'Finance', 'new_role': 'Analyst'}, test_db))
    with closing(get_connection(test_db)) as conn:
        records = conn.execute("\n            SELECT application FROM access_permissions\n            WHERE employee_id = ? AND status = 'Active'\n        ", (employee['employee_id'],)).fetchall()
    active = {row['application'] for row in records}
    assert 'Google Group: finance@example.com' in active
    assert 'Google Group: engineering@example.com' not in active
    assert 'Google Workspace' in active
    assert 'Google Group: all-employees@example.com' in active


def test_integrated_offboarding(test_db, employee, approve_operation):
    provision_workspace(employee['email'], db_path=test_db)
    result = offboard_employee(employee['email'], db_path=test_db, approval_id=approve_operation('EMPLOYEE_OFFBOARDING', employee['email'], {'email': employee['email']}, test_db))
    assert result['status'] == 'Offboarded'
    assert result['total_revoked'] == 7


def test_zero_remaining_permissions(test_db, employee, approve_operation):
    provision_workspace(employee['email'], db_path=test_db)
    offboard_employee(employee['email'], db_path=test_db, approval_id=approve_operation('EMPLOYEE_OFFBOARDING', employee['email'], {'email': employee['email']}, test_db))
    with closing(get_connection(test_db)) as conn:
        count = conn.execute("\n            SELECT COUNT(*) FROM access_permissions\n            WHERE employee_id = ? AND status = 'Active'\n        ", (employee['employee_id'],)).fetchone()[0]
    assert count == 0


def test_offboarded_employee_provisioning(test_db, employee, approve_operation):
    offboard_employee(employee['email'], db_path=test_db, approval_id=approve_operation('EMPLOYEE_OFFBOARDING', employee['email'], {'email': employee['email']}, test_db))
    with pytest.raises(ValueError):
        provision_workspace(employee['email'], db_path=test_db)


def test_unknown_employee(test_db):
    with pytest.raises(ValueError):
        provision_workspace(
            "unknown@example.com", db_path=test_db
        )


def test_workspace_audit_logging(test_db, employee):
    provision_workspace(employee["email"], db_path=test_db)

    with closing(get_connection(test_db)) as conn:
        record = conn.execute("""
            SELECT * FROM audit_logs
            WHERE action = 'WORKSPACE_PROVISIONING'
        """).fetchone()

    assert record is not None
    assert record["status"] == "Success"