import pytest

from security import request_approval, decide_approval


@pytest.fixture
def approve_operation():

    def approve(action, resource, payload, db_path):

        request = request_approval(
            action=action,
            resource=resource,
            requested_by="engineer@example.com",
            reason="Automated test approval",
            payload=payload,
            db_path=db_path
        )

        decide_approval(
            request["approval_id"],
            "manager@example.com",
            "Approved",
            db_path=db_path
        )

        return request["approval_id"]

    return approve