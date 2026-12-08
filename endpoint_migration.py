from contextlib import closing
from database import get_connection, DB_PATH
from security import consume_approval



def register_device(serial_number, employee_id, device_name,
                    operating_system, encryption_enabled,
                    db_path=DB_PATH):

    serial_number = serial_number.strip().upper()
    device_name = device_name.strip()
    operating_system = operating_system.strip()

    if not all([serial_number, device_name, operating_system]):
        raise ValueError("All device fields are required.")

    if not operating_system.lower().startswith("macos"):
        raise ValueError("Only macOS devices are supported.")

    if not isinstance(encryption_enabled, bool):
        raise ValueError("Encryption status must be a boolean.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            employee = conn.execute("""
                SELECT * FROM employees WHERE id = ?
            """, (employee_id,)).fetchone()

            if not employee:
                raise ValueError("Employee not found.")

            if employee["status"] != "Active":
                raise ValueError("Employee is not active.")

            existing = conn.execute("""
                SELECT id FROM devices
                WHERE serial_number = ?
            """, (serial_number,)).fetchone()

            if existing:
                raise ValueError("Device already registered.")

            cursor = conn.execute("""
                INSERT INTO devices (
                    serial_number,
                    employee_id,
                    device_name,
                    operating_system,
                    current_mdm,
                    target_mdm,
                    encryption_enabled,
                    migration_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                serial_number,
                employee_id,
                device_name,
                operating_system,
                "Jamf",
                "Iru",
                int(encryption_enabled),
                "Pending"
            ))

            device_id = cursor.lastrowid

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource, status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Endpoint Migration Engine",
                "REGISTER_DEVICE",
                serial_number,
                "Success",
                f"Device registered: {device_name}"
            ))

    return {
        "device_id": device_id,
        "serial_number": serial_number,
        "employee": employee["name"],
        "device_name": device_name,
        "operating_system": operating_system,
        "current_mdm": "Jamf",
        "target_mdm": "Iru",
        "encryption_enabled": encryption_enabled,
        "migration_status": "Pending"
    }


if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from database import initialize_database
    from okta_lifecycle import onboard_employee

    with TemporaryDirectory() as temp_dir:
        test_db = Path(temp_dir) / "test.db"
        initialize_database(test_db)

        employee = onboard_employee(
            "Alex Morgan",
            "alex@example.com",
            "Engineering",
            "Engineer",
            db_path=test_db
        )

        device = register_device(
            "DEMO-MAC-001",
            employee["employee_id"],
            "MacBook Pro",
            "macOS 15.6",
            True,
            db_path=test_db
        )

        print("Device registered successfully.")
        print("-" * 40)

        for key, value in device.items():
            print(f"{key}: {value}")

def assess_migration_readiness(device_id, db_path=DB_PATH):

    with closing(get_connection(db_path)) as conn:

        device = conn.execute("""
            SELECT devices.*, employees.status AS employee_status
            FROM devices
            LEFT JOIN employees
                ON devices.employee_id = employees.id
            WHERE devices.id = ?
        """, (device_id,)).fetchone()

        if not device:
            raise ValueError("Device not found.")

        checks = {
            "macOS supported": (
                device["operating_system"].lower().startswith("macos")
            ),
            "Encryption enabled": (
                device["encryption_enabled"] == 1
            ),
            "Current MDM is Jamf": (
                device["current_mdm"] == "Jamf"
            ),
            "Target MDM is Iru": (
                device["target_mdm"] == "Iru"
            ),
            "Employee active": (
                device["employee_status"] == "Active"
            ),
            "Migration pending": (
                device["migration_status"] == "Pending"
            )
        }

        failed_checks = [
            name for name, passed in checks.items()
            if not passed
        ]

        readiness_score = round(
            sum(checks.values()) / len(checks) * 100,
            2
        )

        return {
            "device_id": device_id,
            "serial_number": device["serial_number"],
            "device_name": device["device_name"],
            "readiness_score": readiness_score,
            "checks_passed": sum(checks.values()),
            "total_checks": len(checks),
            "failed_checks": failed_checks,
            "readiness_status": (
                "Ready" if not failed_checks else "Blocked"
            )


    
        }

def classify_migration_risk(device_id, db_path=DB_PATH):

    readiness = assess_migration_readiness(
        device_id, db_path=db_path
    )

    failed = readiness["failed_checks"]

    critical_checks = {
        "Encryption enabled",
        "Employee active"
    }

    if not failed:
        risk = "Low"
        action = "Eligible for pilot migration"

    elif critical_checks.intersection(failed):
        risk = "High"
        action = "Block migration and escalate to IT Security"

    else:
        risk = "Medium"
        action = "Remediate failed checks before migration"

    return {
        "device_id": device_id,
        "serial_number": readiness["serial_number"],
        "readiness_score": readiness["readiness_score"],
        "readiness_status": readiness["readiness_status"],
        "risk_level": risk,
        "failed_checks": failed,
        "recommended_action": action
    }


def schedule_pilot_migration(device_id, db_path=DB_PATH):

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            risk = classify_migration_risk(
                device_id, db_path=db_path
            )

            if risk["risk_level"] != "Low":
                raise ValueError(
                    "Migration blocked: "
                    + ", ".join(risk["failed_checks"])
                )

            conn.execute("""
                UPDATE devices
                SET migration_status = 'Pilot Scheduled'
                WHERE id = ?
            """, (device_id,))

            conn.execute("""
                INSERT INTO migration_logs (
                    device_id,
                    migration_stage,
                    status,
                    notes
                )
                VALUES (?, ?, ?, ?)
            """, (
                device_id,
                "Pilot",
                "Scheduled",
                "All prototype readiness checks passed."
            ))

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource,
                    status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Endpoint Migration Engine",
                "SCHEDULE_PILOT",
                risk["serial_number"],
                "Success",
                "Device scheduled for simulated pilot migration."
            ))

    return {
        "device_id": device_id,
        "serial_number": risk["serial_number"],
        "risk_level": risk["risk_level"],
        "source_mdm": "Jamf",
        "target_mdm": "Iru",
        "migration_status": "Pilot Scheduled"
    }

def execute_migration(device_id, db_path=DB_PATH,
                      approval_id=None):

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            device = conn.execute("""
                SELECT devices.*,
                       employees.status AS employee_status
                FROM devices
                LEFT JOIN employees
                    ON devices.employee_id = employees.id
                WHERE devices.id = ?
            """, (device_id,)).fetchone()

            if not device:
                raise ValueError("Device not found.")

            if device["migration_status"] != "Pilot Scheduled":
                raise ValueError(
                    "Device must be scheduled for pilot migration."
                )

            if device["encryption_enabled"] != 1:
                raise ValueError("Migration blocked: Encryption disabled.")

            if device["employee_status"] != "Active":
                raise ValueError("Migration blocked: Employee inactive.")

            if not device["operating_system"].lower().startswith("macos"):
                raise ValueError("Migration blocked: Unsupported OS.")

            if device["current_mdm"] != "Jamf":
                raise ValueError("Unexpected source MDM.")

            if device["target_mdm"] != "Iru":
                raise ValueError("Unexpected target MDM.")
                
            consume_approval(
                conn,
                approval_id,
                "EXECUTE_MIGRATION",
                f"Device #{device_id}",
                {"device_id": device_id}
            )

            conn.execute("""
                UPDATE devices
                SET current_mdm = 'Iru',
                    migration_status = 'Validation Pending'
                WHERE id = ?
            """, (device_id,))

            conn.execute("""
                INSERT INTO migration_logs (
                    device_id, migration_stage,
                    status, notes
                )
                VALUES (?, ?, ?, ?)
            """, (
                device_id,
                "Execution",
                "Success",
                "Simulated migration from Jamf to Iru."
            ))

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource,
                    status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Endpoint Migration Engine",
                "EXECUTE_MIGRATION",
                device["serial_number"],
                "Success",
                "Simulated MDM migration. Validation pending."
            ))

    return {
        "device_id": device_id,
        "serial_number": device["serial_number"],
        "previous_mdm": "Jamf",
        "current_mdm": "Iru",
        "encryption_enabled": True,
        "migration_status": "Validation Pending"
    }

def validate_migration(device_id, enrollment_verified,
                       connectivity_verified, security_verified,
                       db_path=DB_PATH):

    if not all(isinstance(value, bool) for value in [
        enrollment_verified,
        connectivity_verified,
        security_verified
    ]):
        raise ValueError("Validation inputs must be boolean.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            device = conn.execute("""
                SELECT devices.*,
                       employees.status AS employee_status
                FROM devices
                LEFT JOIN employees
                    ON devices.employee_id = employees.id
                WHERE devices.id = ?
            """, (device_id,)).fetchone()

            if not device:
                raise ValueError("Device not found.")

            if device["migration_status"] != "Validation Pending":
                raise ValueError("Device is not awaiting validation.")

            checks = {
                "Iru MDM assigned": (
                    device["current_mdm"] == "Iru"
                ),
                "Encryption enabled": (
                    device["encryption_enabled"] == 1
                ),
                "Employee active": (
                    device["employee_status"] == "Active"
                ),
                "Enrollment verified": enrollment_verified,
                "Connectivity verified": connectivity_verified,
                "Security verified": security_verified
            }

            failed_checks = [
                name for name, passed in checks.items()
                if not passed
            ]

            status = (
                "Completed" if not failed_checks
                else "Validation Failed"
            )

            conn.execute("""
                UPDATE devices
                SET migration_status = ?
                WHERE id = ?
            """, (status, device_id))

            conn.execute("""
                INSERT INTO migration_logs (
                    device_id, migration_stage,
                    status, notes
                )
                VALUES (?, ?, ?, ?)
            """, (
                device_id,
                "Validation",
                status,
                f"Failed checks: {failed_checks}"
            ))

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource,
                    status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Endpoint Migration Engine",
                "VALIDATE_MIGRATION",
                device["serial_number"],
                "Success" if not failed_checks else "Failed",
                f"Validation results: {checks}"
            ))

    return {
        "device_id": device_id,
        "serial_number": device["serial_number"],
        "current_mdm": device["current_mdm"],
        "checks_passed": sum(checks.values()),
        "total_checks": len(checks),
        "failed_checks": failed_checks,
        "migration_status": status,
        "rollback_required": bool(failed_checks)
    }


def rollback_migration(device_id, reason, db_path=DB_PATH,
                       approval_id=None):

    if not reason.strip():
        raise ValueError("Rollback reason is required.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            device = conn.execute("""
                SELECT * FROM devices
                WHERE id = ?
            """, (device_id,)).fetchone()

            if not device:
                raise ValueError("Device not found.")

            if device["migration_status"] != "Validation Failed":
                raise ValueError(
                    "Rollback requires a failed migration."
                )

            if device["current_mdm"] != "Iru":
                raise ValueError("Unexpected current MDM.")

            consume_approval(
                conn,
                approval_id,
                "ROLLBACK_MIGRATION",
                f"Device #{device_id}",
                {
                    "device_id": device_id,
                    "reason": reason
                }
            )

            conn.execute("""
                UPDATE devices
                SET current_mdm = 'Jamf',
                    migration_status = 'Rolled Back'
                WHERE id = ?
            """, (device_id,))

            conn.execute("""
                INSERT INTO migration_logs (
                    device_id, migration_stage,
                    status, notes
                )
                VALUES (?, ?, ?, ?)
            """, (
                device_id,
                "Rollback",
                "Success",
                reason
            ))

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource,
                    status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Endpoint Migration Engine",
                "ROLLBACK_MIGRATION",
                device["serial_number"],
                "Success",
                f"Simulated rollback to Jamf: {reason}"
            ))

    return {
        "device_id": device_id,
        "serial_number": device["serial_number"],
        "previous_mdm": "Iru",
        "current_mdm": "Jamf",
        "migration_status": "Rolled Back",
        "rollback_reason": reason
    }
