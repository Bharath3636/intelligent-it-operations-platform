from contextlib import closing
from database import get_connection, DB_PATH


DEPARTMENT_GROUPS = {
    "Engineering": ["engineering@example.com"],
    "Finance": ["finance@example.com"],
    "Operations": ["operations@example.com"],
    "HR": ["hr@example.com"]
}


def provision_workspace(email, db_path=DB_PATH):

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

            if employee["status"] != "Active":
                raise ValueError("Employee is not active.")

            employee_id = employee["id"]
            department = employee["department"]

            if department not in DEPARTMENT_GROUPS:
                raise ValueError("Unsupported department.")

            groups = [
                "all-employees@example.com",
                *DEPARTMENT_GROUPS[department]
            ]

            resources = ["Google Workspace"] + [
                f"Google Group: {group}" for group in groups
            ]

            provisioned = []

            for resource in resources:

                existing = conn.execute("""
                    SELECT status FROM access_permissions
                    WHERE employee_id = ?
                    AND application = ?
                """, (employee_id, resource)).fetchone()

                if existing and existing["status"] == "Active":
                    continue

                conn.execute("""
                    INSERT INTO access_permissions (
                        employee_id, application,
                        access_level, status
                    )
                    VALUES (?, ?, 'Standard', 'Active')
                    ON CONFLICT(employee_id, application)
                    DO UPDATE SET status = 'Active',
                                  access_level = 'Standard'
                """, (employee_id, resource))

                provisioned.append(resource)

            if provisioned:
                conn.execute("""
                    INSERT INTO audit_logs (
                        actor, action, resource,
                        status, details
                    )
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    "Google Workspace Engine",
                    "WORKSPACE_PROVISIONING",
                    email,
                    "Success",
                    f"Simulated provisioning: {provisioned}"
                ))

    return {
        "email": email,
        "department": department,
        "workspace_account": "Active",
        "groups": groups,
        "resources_provisioned": len(provisioned),
        "status": (
            "Provisioned" if provisioned
            else "Already provisioned"
        )
    }


if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from database import initialize_database
    from okta_lifecycle import onboard_employee

    with TemporaryDirectory() as temp_dir:
        test_db = Path(temp_dir) / "test.db"
        initialize_database(test_db)

        onboard_employee(
            "Alex Morgan",
            "alex.morgan@example.com",
            "Engineering",
            "Software Engineer",
            db_path=test_db
        )

        result = provision_workspace(
            "alex.morgan@example.com",
            db_path=test_db
        )

        print("Google Workspace provisioning completed.")
        print("-" * 40)

        for key, value in result.items():
            print(f"{key}: {value}")