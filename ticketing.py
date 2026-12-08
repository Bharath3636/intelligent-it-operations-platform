from contextlib import closing
from database import get_connection, DB_PATH


CATEGORY_RULES = {
    "Identity": (
        ["password", "mfa", "okta", "login", "account", "sso"],
        "Identity & Access Management"
    ),
    "Network": (
        ["wifi", "wi-fi", "vpn", "dns", "network", "internet"],
        "Network Operations"
    ),
    "Endpoint": (
        ["macbook", "jamf", "iru", "laptop", "mdm", "encryption"],
        "Endpoint Management"
    ),
    "SaaS": (
        ["google workspace", "gmail", "slack", "license"],
        "Application Support"
    ),
    "Employee Lifecycle": (
        ["onboarding", "offboarding", "new hire", "termination"],
        "IT Operations"
    )
}


def classify_ticket(title, description):
    text = f"{title} {description}".lower()

    for category, (keywords, team) in CATEGORY_RULES.items():
        if any(keyword in text for keyword in keywords):
            return category, team

    return "General IT", "IT Service Desk"


def determine_priority(title, description):
    text = f"{title} {description}".lower()

    if any(word in text for word in [
        "security breach", "all users", "company-wide",
        "complete outage", "compromised"
    ]):
        return "Critical"

    if any(word in text for word in [
        "cannot login", "unable to work",
        "locked out", "urgent", "device lost"
    ]):
        return "High"

    if any(word in text for word in [
        "request", "information", "how to"
    ]):
        return "Low"

    return "Medium"


def create_ticket(title, description, employee_id=None,
                  db_path=DB_PATH):

    if not title.strip() or not description.strip():
        raise ValueError("Title and description are required.")

    category, team = classify_ticket(title, description)
    priority = determine_priority(title, description)

    with closing(get_connection(db_path)) as conn:
        with conn:
            cursor = conn.execute("""
                INSERT INTO tickets (
                    employee_id, title, description,
                    category, priority, status, assigned_team
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                employee_id, title, description,
                category, priority, "Open", team
            ))

            ticket_id = cursor.lastrowid

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource, status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Ticketing Engine",
                "CREATE_TICKET",
                f"Ticket #{ticket_id}",
                "Success",
                f"Category: {category}, Priority: {priority}"
            ))

    return {
        "ticket_id": ticket_id,
        "title": title,
        "category": category,
        "priority": priority,
        "assigned_team": team,
        "status": "Open"
    }


if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from database import initialize_database

    with TemporaryDirectory() as temp_dir:
        test_db = Path(temp_dir) / "test.db"
        initialize_database(test_db)

        ticket = create_ticket(
            "Okta login issue",
            "Employee cannot login and is locked out.",
            db_path=test_db
        )

        print("Ticket created successfully.")
        print("-" * 40)

        for key, value in ticket.items():
            print(f"{key}: {value}")