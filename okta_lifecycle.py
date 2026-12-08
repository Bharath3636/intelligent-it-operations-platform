from contextlib import closing
from database import get_connection, DB_PATH
from security import consume_approval


ROLE_ACCESS = {
    "Engineering": ["Okta", "Slack", "GitHub", "Jira"],
    "Finance": ["Okta", "Slack", "Finance Portal"],
    "Operations": ["Okta", "Slack", "Jira"],
    "HR": ["Okta", "Slack", "HR Portal"]
}


def onboard_employee(name, email, department, role,
                     db_path=DB_PATH):

    if not all(value.strip() for value in [
        name, email, department, role
    ]):
        raise ValueError("All employee fields are required.")

    name = name.strip()
    email = email.strip().lower()
    department = department.strip()
    role = role.strip()

    if department not in ROLE_ACCESS:
        raise ValueError("Unsupported department.")

    if "@" not in email:
        raise ValueError("Invalid email address.")

    applications = ROLE_ACCESS[department]

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            existing = conn.execute("""
                SELECT * FROM employees WHERE email = ?
            """, (email,)).fetchone()

            if existing:
                return {
                    "employee_id": existing["id"],
                    "email": email,
                    "status": "Already exists",
                    "applications_provisioned": 0
                }

            cursor = conn.execute("""
                INSERT INTO employees (
                    name, email, department, role, status
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                name, email, department, role, "Active"
            ))

            employee_id = cursor.lastrowid

            for application in applications:
                conn.execute("""
                    INSERT INTO access_permissions (
                        employee_id, application,
                        access_level, status
                    )
                    VALUES (?, ?, ?, ?)
                """, (
                    employee_id,
                    application,
                    "Standard",
                    "Active"
                ))

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource, status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Okta Lifecycle Engine",
                "EMPLOYEE_ONBOARDING",
                email,
                "Success",
                f"Simulated access provisioned: {', '.join(applications)}"
            ))

    return {
        "employee_id": employee_id,
        "name": name,
        "email": email,
        "department": department,
        "role": role,
        "status": "Active",
        "applications_provisioned": len(applications),
        "applications": applications
    }

def move_employee(email, new_department, new_role,
                  db_path=DB_PATH, approval_id=None):

    email = email.strip().lower()
    new_department = new_department.strip()
    new_role = new_role.strip()

    if new_department not in ROLE_ACCESS:
        raise ValueError("Unsupported department.")

    if not new_role:
        raise ValueError("New role is required.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            employee = conn.execute("""
                SELECT * FROM employees WHERE email = ?
            """, (email,)).fetchone()

            if not employee:
                raise ValueError("Employee not found.")

            if employee["status"] != "Active":
                raise ValueError("Employee is not active.")


            consume_approval(
                conn,
                approval_id,
                "EMPLOYEE_TRANSFER",
                email,
                {
                    "email": email,
                    "new_department": new_department,
                    "new_role": new_role
                }
            )


            employee_id = employee["id"]
            old_department = employee["department"]

            current_access = {
                row["application"]
                for row in conn.execute("""
                    SELECT application
                    FROM access_permissions
                    WHERE employee_id = ?
                    AND status = 'Active'
                """, (employee_id,))
            }

            required_access = set(
                ROLE_ACCESS[new_department]
            )

            if "Google Workspace" in current_access:
                from google_workspace import DEPARTMENT_GROUPS

                required_access.add("Google Workspace")
                required_access.add(
                    "Google Group: all-employees@example.com"
                )

                for group in DEPARTMENT_GROUPS[new_department]:
                    required_access.add(f"Google Group: {group}")
            

            revoke = current_access - required_access
            grant = required_access - current_access
            retain = current_access & required_access

            for application in sorted(revoke):
                conn.execute("""
                    UPDATE access_permissions
                    SET status = 'Revoked'
                    WHERE employee_id = ?
                    AND application = ?
                """, (employee_id, application))

            for application in sorted(grant):
                conn.execute("""
                    INSERT INTO access_permissions (
                        employee_id, application,
                        access_level, status
                    )
                    VALUES (?, ?, 'Standard', 'Active')
                    ON CONFLICT(employee_id, application)
                    DO UPDATE SET status = 'Active',
                                  access_level = 'Standard'
                """, (employee_id, application))

            conn.execute("""
                UPDATE employees
                SET department = ?, role = ?
                WHERE id = ?
            """, (
                new_department, new_role, employee_id
            ))

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource, status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Okta Lifecycle Engine",
                "EMPLOYEE_TRANSFER",
                email,
                "Success",
                f"{old_department} -> {new_department}; "
                f"Granted: {sorted(grant)}; "
                f"Revoked: {sorted(revoke)}"
            ))

    return {
        "email": email,
        "old_department": old_department,
        "new_department": new_department,
        "new_role": new_role,
        "access_granted": sorted(grant),
        "access_revoked": sorted(revoke),
        "access_retained": sorted(retain),
        "status": "Transfer completed"
    }

if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from database import initialize_database

    with TemporaryDirectory() as temp_dir:
        test_db = Path(temp_dir) / "test.db"
        initialize_database(test_db)

        employee = onboard_employee(
            "Alex Morgan",
            "alex.morgan@example.com",
            "Engineering",
            "Software Engineer",
            db_path=test_db
        )

        print("Employee onboarding completed.")
        print("-" * 40)

        for key, value in employee.items():
            print(f"{key}: {value}")

def offboard_employee(email, db_path=DB_PATH,
                       approval_id=None):

    email = email.strip().lower()

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            employee = conn.execute("""
                SELECT * FROM employees
                WHERE email = ?
            """, (email,)).fetchone()

            if not employee:
                raise ValueError("Employee not found.")

            if employee["status"] == "Offboarded":
                return {
                    "email": email,
                    "status": "Already offboarded",
                    "access_revoked": []
                }


            consume_approval(
                conn,
                approval_id,
                "EMPLOYEE_OFFBOARDING",
                email,
                {"email": email}
            )


            employee_id = employee["id"]

            applications = [
                row["application"]
                for row in conn.execute("""
                    SELECT application
                    FROM access_permissions
                    WHERE employee_id = ?
                    AND status = 'Active'
                    ORDER BY application
                """, (employee_id,))
            ]

            conn.execute("""
                UPDATE access_permissions
                SET status = 'Revoked'
                WHERE employee_id = ?
                AND status = 'Active'
            """, (employee_id,))

            conn.execute("""
                UPDATE employees
                SET status = 'Offboarded'
                WHERE id = ?
            """, (employee_id,))

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource, status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Okta Lifecycle Engine",
                "EMPLOYEE_OFFBOARDING",
                email,
                "Success",
                f"Access revoked: {', '.join(applications)}"
            ))

    return {
        "employee_id": employee_id,
        "email": email,
        "status": "Offboarded",
        "access_revoked": applications,
        "total_revoked": len(applications)
    }