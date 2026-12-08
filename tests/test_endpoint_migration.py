import pytest
from contextlib import closing

from database import initialize_database, get_connection
from okta_lifecycle import onboard_employee

from endpoint_migration import (
    register_device,
    assess_migration_readiness,
    classify_migration_risk,
    schedule_pilot_migration,
    execute_migration,
    validate_migration,
    rollback_migration
)


@pytest.fixture
def test_db(tmp_path):
    db = tmp_path / "test.db"
    initialize_database(db)
    return db


@pytest.fixture
def employee(test_db):
    return onboard_employee(
        "Alex Morgan",
        "alex@example.com",
        "Engineering",
        "Engineer",
        db_path=test_db
    )


@pytest.fixture
def device(test_db, employee):
    return register_device(
        "DEMO-MAC-001",
        employee["employee_id"],
        "MacBook Pro",
        "macOS 15.6",
        True,
        db_path=test_db
    )


@pytest.fixture
def insecure_device(test_db, employee):
    return register_device(
        "DEMO-MAC-002",
        employee["employee_id"],
        "MacBook Air",
        "macOS 15.6",
        False,
        db_path=test_db
    )


def test_device_registration(device):
    assert device["current_mdm"] == "Jamf"
    assert device["target_mdm"] == "Iru"
    assert device["migration_status"] == "Pending"


def test_duplicate_device(test_db, employee, device):
    with pytest.raises(ValueError, match="already registered"):
        register_device(
            "DEMO-MAC-001",
            employee["employee_id"],
            "MacBook Pro",
            "macOS 15.6",
            True,
            db_path=test_db
        )


def test_migration_readiness(test_db, device):
    result = assess_migration_readiness(
        device["device_id"], db_path=test_db
    )

    assert result["readiness_score"] == 100
    assert result["readiness_status"] == "Ready"


def test_insecure_device_readiness(test_db, insecure_device):
    result = assess_migration_readiness(
        insecure_device["device_id"], db_path=test_db
    )

    assert result["readiness_status"] == "Blocked"
    assert "Encryption enabled" in result["failed_checks"]


def test_low_risk_classification(test_db, device):
    result = classify_migration_risk(
        device["device_id"], db_path=test_db
    )

    assert result["risk_level"] == "Low"


def test_high_risk_classification(test_db, insecure_device):
    result = classify_migration_risk(
        insecure_device["device_id"], db_path=test_db
    )

    assert result["risk_level"] == "High"


def test_pilot_scheduling(test_db, device):
    result = schedule_pilot_migration(
        device["device_id"], db_path=test_db
    )

    assert result["migration_status"] == "Pilot Scheduled"


def test_block_high_risk_pilot(test_db, insecure_device):
    with pytest.raises(ValueError, match="Migration blocked"):
        schedule_pilot_migration(
            insecure_device["device_id"], db_path=test_db
        )

    with closing(get_connection(test_db)) as conn:
        record = conn.execute(
            "SELECT migration_status FROM devices WHERE id = ?",
            (insecure_device["device_id"],)
        ).fetchone()

    assert record["migration_status"] == "Pending"


def test_unscheduled_migration(test_db, device):
    with pytest.raises(ValueError, match="scheduled"):
        execute_migration(
            device["device_id"], db_path=test_db
        )


def test_migration_execution(test_db, device, approve_operation):
    device_id = device["device_id"]

    schedule_pilot_migration(device_id, db_path=test_db)

    approval_id = approve_operation(
        "EXECUTE_MIGRATION",
        f"Device #{device_id}",
        {"device_id": device_id},
        test_db
    )

    result = execute_migration(
        device_id,
        db_path=test_db,
        approval_id=approval_id
    )

    assert result["previous_mdm"] == "Jamf"
    assert result["current_mdm"] == "Iru"
    assert result["migration_status"] == "Validation Pending"


def test_successful_validation(test_db, device, approve_operation):
    device_id = device["device_id"]

    schedule_pilot_migration(device_id, db_path=test_db)

    approval_id = approve_operation(
        "EXECUTE_MIGRATION",
        f"Device #{device_id}",
        {"device_id": device_id},
        test_db
    )

    execute_migration(
        device_id,
        db_path=test_db,
        approval_id=approval_id
    )

    result = validate_migration(
        device_id, True, True, True, db_path=test_db
    )

    assert result["migration_status"] == "Completed"
    assert result["checks_passed"] == 6
    assert result["rollback_required"] is False


def test_failed_validation(test_db, device, approve_operation):
    device_id = device["device_id"]

    schedule_pilot_migration(device_id, db_path=test_db)

    approval_id = approve_operation(
        "EXECUTE_MIGRATION",
        f"Device #{device_id}",
        {"device_id": device_id},
        test_db
    )

    execute_migration(
        device_id,
        db_path=test_db,
        approval_id=approval_id
    )

    result = validate_migration(
        device_id, True, False, True, db_path=test_db
    )

    assert result["migration_status"] == "Validation Failed"
    assert result["rollback_required"] is True
    assert "Connectivity verified" in result["failed_checks"]


def test_successful_rollback(test_db, device, approve_operation):
    device_id = device['device_id']
    schedule_pilot_migration(device_id, db_path=test_db)
    execute_migration(device_id, db_path=test_db, approval_id=approve_operation('EXECUTE_MIGRATION', f'Device #{device_id}', {'device_id': device_id}, test_db))
    validate_migration(device_id, True, False, True, db_path=test_db)
    result = rollback_migration(device_id, 'Connectivity validation failed', db_path=test_db, approval_id=approve_operation('ROLLBACK_MIGRATION', f'Device #{device_id}', {'device_id': device_id, 'reason': 'Connectivity validation failed'}, test_db))
    assert result['current_mdm'] == 'Jamf'
    assert result['migration_status'] == 'Rolled Back'
    with closing(get_connection(test_db)) as conn:
        record = conn.execute('SELECT * FROM devices WHERE id = ?', (device_id,)).fetchone()
    assert record['current_mdm'] == 'Jamf'
    assert record['migration_status'] == 'Rolled Back'


def test_prevent_invalid_rollback(test_db, device, approve_operation):
    device_id = device['device_id']
    schedule_pilot_migration(device_id, db_path=test_db)
    execute_migration(device_id, db_path=test_db, approval_id=approve_operation('EXECUTE_MIGRATION', f'Device #{device_id}', {'device_id': device_id}, test_db))
    validate_migration(device_id, True, True, True, db_path=test_db)
    with pytest.raises(ValueError, match='Rollback requires a failed migration'):
        rollback_migration(device_id, 'Accidental rollback', db_path=test_db)


def test_migration_audit_logging(test_db, device, approve_operation):
    device_id = device['device_id']
    schedule_pilot_migration(device_id, db_path=test_db)
    execute_migration(device_id, db_path=test_db, approval_id=approve_operation('EXECUTE_MIGRATION', f'Device #{device_id}', {'device_id': device_id}, test_db))
    validate_migration(device_id, True, True, True, db_path=test_db)
    with closing(get_connection(test_db)) as conn:
        records = conn.execute("\n            SELECT action FROM audit_logs\n            WHERE actor = 'Endpoint Migration Engine'\n            ORDER BY id\n        ").fetchall()
    assert [row['action'] for row in records] == ['REGISTER_DEVICE', 'SCHEDULE_PILOT', 'EXECUTE_MIGRATION', 'VALIDATE_MIGRATION']


def test_migration_history(test_db, device, approve_operation):
    device_id = device['device_id']
    schedule_pilot_migration(device_id, db_path=test_db)
    execute_migration(device_id, db_path=test_db, approval_id=approve_operation('EXECUTE_MIGRATION', f'Device #{device_id}', {'device_id': device_id}, test_db))
    validate_migration(device_id, True, False, True, db_path=test_db)
    rollback_migration(device_id, 'Connectivity failure', db_path=test_db, approval_id=approve_operation('ROLLBACK_MIGRATION', f'Device #{device_id}', {'device_id': device_id, 'reason': 'Connectivity failure'}, test_db))
    with closing(get_connection(test_db)) as conn:
        records = conn.execute('\n            SELECT migration_stage FROM migration_logs\n            WHERE device_id = ?\n            ORDER BY id\n        ', (device_id,)).fetchall()
    assert [row['migration_stage'] for row in records] == ['Pilot', 'Execution', 'Validation', 'Rollback']
