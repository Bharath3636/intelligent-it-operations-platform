import json
from contextlib import closing
from database import get_connection, DB_PATH


SENSITIVE_ACTIONS = {
    "EXECUTE_MIGRATION",
    "ROLLBACK_MIGRATION",
    "EMPLOYEE_OFFBOARDING",
    "EMPLOYEE_TRANSFER"
}


def request_approval(action, resource, requested_by,
                     reason, payload=None, db_path=DB_PATH):

    action = action.strip().upper()
    resource = resource.strip()
    requested_by = requested_by.strip().lower()
    reason = reason.strip()

    if action not in SENSITIVE_ACTIONS:
        raise ValueError("Unsupported approval action.")

    if not all([resource, requested_by, reason]):
        raise ValueError("All approval fields are required.")

    if payload is None:
        payload = {}

    if not isinstance(payload, dict):
        raise ValueError("Payload must be a dictionary.")

    serialized_payload = json.dumps(
        payload, sort_keys=True, allow_nan=False
    )

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            cursor = conn.execute("""
                INSERT INTO approvals (
                    action, resource, payload,
                    requested_by, reason, status
                )
                VALUES (?, ?, ?, ?, ?, 'Pending')
            """, (
                action,
                resource,
                serialized_payload,
                requested_by,
                reason
            ))

            approval_id = cursor.lastrowid

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource,
                    status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                requested_by,
                "REQUEST_APPROVAL",
                resource,
                "Pending",
                f"Approval #{approval_id}: {action}"
            ))

    return {
        "approval_id": approval_id,
        "action": action,
        "resource": resource,
        "requested_by": requested_by,
        "reason": reason,
        "status": "Pending"
    }


if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from database import initialize_database

    with TemporaryDirectory() as temp_dir:
        test_db = Path(temp_dir) / "test.db"
        initialize_database(test_db)

        result = request_approval(
            action="EXECUTE_MIGRATION",
            resource="Device #1",
            requested_by="it.engineer@example.com",
            reason="Scheduled Jamf-to-Iru pilot migration",
            payload={"device_id": 1},
            db_path=test_db
        )

        print("Approval request created successfully.")
        print("-" * 40)

        for key, value in result.items():
            print(f"{key}: {value}")



def decide_approval(approval_id, approver, decision,
                    notes="", db_path=DB_PATH):

    approver = approver.strip().lower()
    decision = decision.strip().capitalize()
    notes = notes.strip()

    if not approver:
        raise ValueError("Approver is required.")

    if decision not in {"Approved", "Rejected"}:
        raise ValueError("Invalid approval decision.")

    if decision == "Rejected" and not notes:
        raise ValueError("Rejection reason is required.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            approval = conn.execute("""
                SELECT * FROM approvals
                WHERE id = ?
            """, (approval_id,)).fetchone()

            if not approval:
                raise ValueError("Approval request not found.")

            if approval["status"] != "Pending":
                raise ValueError("Approval request already decided.")

            if approval["requested_by"] == approver:
                raise ValueError("Self-approval is not permitted.")

            conn.execute("""
                UPDATE approvals
                SET approved_by = ?,
                    status = ?,
                    decision_notes = ?,
                    decided_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (
                approver,
                decision,
                notes,
                approval_id
            ))

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource,
                    status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                approver,
                "APPROVAL_DECISION",
                approval["resource"],
                decision,
                f"Approval #{approval_id}: {notes}"
            ))

    return {
        "approval_id": approval_id,
        "action": approval["action"],
        "resource": approval["resource"],
        "requested_by": approval["requested_by"],
        "decided_by": approver,
        "status": decision,
        "decision_notes": notes
    }


def consume_approval(conn, approval_id, action,
                     resource, payload=None):

    if not conn.in_transaction:
        raise ValueError("An active transaction is required.")

    if approval_id is None:
        raise ValueError("Valid approval is required.")

    action = action.strip().upper()
    resource = resource.strip()

    if payload is None:
        payload = {}

    serialized_payload = json.dumps(
        payload, sort_keys=True, allow_nan=False
    )

    approval = conn.execute("""
        SELECT * FROM approvals
        WHERE id = ?
    """, (approval_id,)).fetchone()

    if not approval:
        raise ValueError("Approval request not found.")

    if approval["status"] != "Approved":
        raise ValueError(
            f"Approval cannot be used: {approval['status']}"
        )

    if approval["action"] != action:
        raise ValueError("Approval action mismatch.")

    if approval["resource"] != resource:
        raise ValueError("Approval resource mismatch.")

    if approval["payload"] != serialized_payload:
        raise ValueError("Approval payload mismatch.")

    cursor = conn.execute("""
        UPDATE approvals
        SET status = 'Executed',
            executed_at = CURRENT_TIMESTAMP
        WHERE id = ? AND status = 'Approved'
    """, (approval_id,))

    if cursor.rowcount != 1:
        raise ValueError("Approval could not be consumed.")

    conn.execute("""
        INSERT INTO audit_logs (
            actor, action, resource, status, details
        )
        VALUES (?, ?, ?, ?, ?)
    """, (
        "Approval Engine",
        "CONSUME_APPROVAL",
        resource,
        "Success",
        f"Approval #{approval_id}: {action}"
    ))

    return {
        "approval_id": approval_id,
        "action": action,
        "resource": resource,
        "status": "Executed"
    }