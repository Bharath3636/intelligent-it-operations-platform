"""Local IT operations portfolio demo. All external services are simulated."""
import json
from contextlib import closing

import pandas as pd
import streamlit as st

from database import initialize_database, get_connection
from ticketing import create_ticket
from knowledge_base import add_article, recommend_articles
from okta_lifecycle import ROLE_ACCESS, onboard_employee, move_employee, offboard_employee
from google_workspace import provision_workspace
from endpoint_migration import (
    register_device, classify_migration_risk, schedule_pilot_migration,
    execute_migration, validate_migration, rollback_migration,
)
from security import request_approval, decide_approval

st.set_page_config(page_title="IT Operations Platform", page_icon="🛠️", layout="wide")
initialize_database()

ENGINEER = "engineer@example.com"
MANAGER = "manager@example.com"


def records(sql, params=()):
    with closing(get_connection()) as conn:
        return [dict(row) for row in conn.execute(sql, params)]


def count(sql, params=()):
    with closing(get_connection()) as conn:
        return conn.execute(sql, params).fetchone()[0]


def table(rows):
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    else:
        st.info("No records yet.")


def run_action(fn, *args, **kwargs):
    try:
        result = fn(*args, **kwargs)
    except Exception as exc:
        st.error(str(exc))
        return
    st.session_state["notice"] = f"Operation completed: {result}"
    st.rerun()


def request(action, resource, payload, reason):
    return request_approval(action, resource, ENGINEER, reason, payload=payload)


def execute_approved(approval_id):
    # Backend functions enforce status, action, resource and exact payload
    # inside their own write transaction. No direct updates here.
    rows = records("SELECT * FROM approvals WHERE id = ?", (approval_id,))
    if not rows or rows[0]["status"] != "Approved":
        raise ValueError("An approved request is required.")
    approval = rows[0]
    payload = json.loads(approval["payload"])
    action = approval["action"]
    if action == "EXECUTE_MIGRATION":
        return execute_migration(payload["device_id"], approval_id=approval_id)
    if action == "ROLLBACK_MIGRATION":
        return rollback_migration(payload["device_id"], payload["reason"], approval_id=approval_id)
    if action == "EMPLOYEE_TRANSFER":
        return move_employee(payload["email"], payload["new_department"], payload["new_role"], approval_id=approval_id)
    if action == "EMPLOYEE_OFFBOARDING":
        return offboard_employee(payload["email"], approval_id=approval_id)
    raise ValueError("Unsupported action.")


def seed_demo():
    """Populate an empty demo database via the existing service functions."""
    if any(count(f"SELECT COUNT(*) FROM {name}") for name in (
        "employees", "devices", "tickets", "knowledge_base", "approvals", "audit_logs"
    )):
        raise ValueError("Demo seeding is available only on an empty database.")
    alex = onboard_employee("Alex Morgan", "alex@example.com", "Engineering", "Engineer")
    maya = onboard_employee("Maya Chen", "maya@example.com", "Finance", "Analyst")
    provision_workspace(alex["email"])
    provision_workspace(maya["email"])
    register_device("DEMO-MAC-001", alex["employee_id"], "MacBook Pro", "macOS 15.6", True)
    register_device("DEMO-MAC-002", maya["employee_id"], "MacBook Air", "macOS 15.6", False)
    create_ticket("Okta login issue", "Employee cannot login", alex["employee_id"])
    create_ticket("Office Wi-Fi outage", "Company-wide internet outage", maya["employee_id"])
    create_ticket("Google Workspace", "Request additional license", maya["employee_id"])
    add_article("Resolve Okta MFA login issues", "Identity", "Okta MFA login failure", "Verify employee identity and follow the approved MFA recovery procedure.")
    add_article("Troubleshoot office Wi-Fi", "Network", "Wi-Fi internet outage connectivity failure", "Check access point availability, DHCP and DNS; escalate widespread outages.")
    add_article("MacBook encryption readiness", "Endpoint", "MacBook FileVault encryption disabled", "Escalate to endpoint management and verify encryption before scheduling migration.")
    return "Synthetic demo records created."


st.sidebar.title("IT Operations")
page = st.sidebar.radio("Workspace", ["Overview", "Service desk", "Employee lifecycle", "Endpoint migration", "Approvals", "Audit trail"])
st.sidebar.divider()
st.sidebar.caption("Local portfolio prototype • SQLite • Synthetic data")
st.sidebar.warning("Demo identities only. No authentication or live Okta, Google Workspace, Jamf or Iru connections.")
if "notice" in st.session_state:
    st.success(st.session_state.pop("notice"))

if page == "Overview":
    st.title("IT Operations Command Center")
    st.caption("Service delivery · Identity lifecycle · Endpoint migration · Change approvals")
    metrics = st.columns(4)
    metrics[0].metric("Open tickets", count("SELECT COUNT(*) FROM tickets WHERE status = 'Open'"))
    metrics[1].metric("Active employees", count("SELECT COUNT(*) FROM employees WHERE status = 'Active'"))
    metrics[2].metric("Managed Macs", count("SELECT COUNT(*) FROM devices"))
    metrics[3].metric("Pending approvals", count("SELECT COUNT(*) FROM approvals WHERE status = 'Pending'"))
    cols = st.columns(2)
    with cols[0]:
        st.subheader("Tickets by priority")
        rows = records("SELECT priority, COUNT(*) AS tickets FROM tickets GROUP BY priority")
        if rows:
            st.bar_chart(pd.DataFrame(rows).set_index("priority"))
        else:
            st.info("No tickets yet.")
    with cols[1]:
        st.subheader("Migration status")
        rows = records("SELECT migration_status, COUNT(*) AS devices FROM devices GROUP BY migration_status")
        if rows:
            st.bar_chart(pd.DataFrame(rows).set_index("migration_status"))
        else:
            st.info("No registered devices yet.")
    st.subheader("Recent administrative activity")
    table(records("SELECT created_at, actor, action, resource, status FROM audit_logs ORDER BY id DESC LIMIT 10"))
    st.divider()
    st.caption("Optional: populate an empty database with fictional employees, tickets, articles and Macs.")
    if st.button("Load synthetic demo data"):
        run_action(seed_demo)

elif page == "Service desk":
    st.title("Intelligent service desk")
    tickets_tab, kb_tab = st.tabs(["Tickets & recommendations", "Knowledge base"])
    with tickets_tab:
        with st.form("new_ticket"):
            title = st.text_input("Issue title", placeholder="Okta login issue")
            description = st.text_area("Description", placeholder="Employee cannot login after MFA failure")
            submitted = st.form_submit_button("Classify and create ticket")
        if submitted:
            try:
                result = create_ticket(title, description)
                st.session_state["ticket_result"] = result
                st.session_state["ticket_query"] = f"{title} {description}"
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
        if "ticket_result" in st.session_state:
            result = st.session_state["ticket_result"]
            st.success(f"Ticket #{result['ticket_id']} · {result['category']} · {result['priority']} · {result['assigned_team']}")
            st.markdown("**Suggested resolutions**")
            articles = recommend_articles(st.session_state["ticket_query"], category=result["category"])
            if not articles:
                st.info("No matching knowledge article. Manual triage recommended.")
            for article in articles:
                with st.expander(f"{article['title']} (match score: {article['relevance_score']})"):
                    st.write(article["resolution"])
        st.subheader("Ticket queue")
        table(records("SELECT id, title, category, priority, assigned_team, status, created_at FROM tickets ORDER BY id DESC"))
    with kb_tab:
        with st.form("article"):
            article_title = st.text_input("Article title")
            category = st.selectbox("Category", ["Identity", "Network", "Endpoint", "SaaS", "Employee Lifecycle", "General IT"])
            symptoms = st.text_area("Symptoms and keywords")
            resolution = st.text_area("Resolution procedure")
            add = st.form_submit_button("Save article")
        if add:
            run_action(add_article, article_title, category, symptoms, resolution)
        query = st.text_input("Search documented solutions")
        if query.strip():
            table(recommend_articles(query))
        else:
            table(records("SELECT id, title, category, symptoms, resolution FROM knowledge_base ORDER BY id DESC"))
    st.caption("Classification and recommendations are explainable keyword rules, not an LLM.")

elif page == "Employee lifecycle":
    st.title("Joiners, movers and leavers")
    with st.form("joiner"):
        st.subheader("Onboard employee")
        name = st.text_input("Employee name")
        email = st.text_input("Demo email address", placeholder="new.employee@example.com")
        department = st.selectbox("Department", list(ROLE_ACCESS))
        role = st.text_input("Role")
        submit = st.form_submit_button("Provision identity and application access")
    if submit:
        run_action(onboard_employee, name, email, department, role)
    active = records("SELECT id, name, email, department FROM employees WHERE status = 'Active' ORDER BY id")
    if active:
        people = {row["email"]: row for row in active}
        selected = st.selectbox("Active employee", list(people), format_func=lambda x: f"{people[x]['name']} · {x}")
        if st.button("Provision Google Workspace and groups"):
            run_action(provision_workspace, selected)
        left, right = st.columns(2)
        with left:
            with st.form("mover"):
                st.subheader("Request department transfer")
                new_dept = st.selectbox("Destination department", list(ROLE_ACCESS))
                new_role = st.text_input("New role")
                reason = st.text_input("Transfer justification")
                transfer = st.form_submit_button("Request transfer approval")
            if transfer:
                if not new_role.strip():
                    st.error("New role is required.")
                else:
                    run_action(request, "EMPLOYEE_TRANSFER", selected, {"email": selected, "new_department": new_dept, "new_role": new_role.strip()}, reason)
        with right:
            with st.form("leaver"):
                st.subheader("Request offboarding")
                reason_off = st.text_input("Offboarding justification")
                off = st.form_submit_button("Request offboarding approval")
            if off:
                run_action(request, "EMPLOYEE_OFFBOARDING", selected, {"email": selected}, reason_off)
        st.caption("Transfer and offboarding requests must be approved and executed from the Approvals page.")
    st.subheader("Employee directory")
    table(records("SELECT id, name, email, department, role, status FROM employees ORDER BY id"))
    st.subheader("Application and group permissions")
    table(records("SELECT e.email, p.application, p.access_level, p.status FROM access_permissions p JOIN employees e ON p.employee_id = e.id ORDER BY e.id, p.application"))

elif page == "Endpoint migration":
    st.title("Jamf → Iru migration control center")
    employees = records("SELECT id, name, email FROM employees WHERE status = 'Active' ORDER BY id")
    if employees:
        employee_map = {row["id"]: row for row in employees}
        with st.expander("Register a synthetic Mac", expanded=True):
            with st.form("register_mac"):
                serial = st.text_input("Serial number", placeholder="DEMO-MAC-003")
                owner = st.selectbox("Assigned employee", list(employee_map), format_func=lambda x: employee_map[x]["email"])
                model = st.selectbox("Device model", ["MacBook Pro", "MacBook Air", "Mac mini"])
                os = st.text_input("Operating system", value="macOS 15.6")
                encrypted = st.checkbox("Encryption enabled", value=True)
                reg = st.form_submit_button("Register device")
            if reg:
                run_action(register_device, serial, owner, model, os, encrypted)
    else:
        st.info("Onboard an employee before registering a device.")
    devices = records("SELECT * FROM devices ORDER BY id")
    st.subheader("Fleet inventory")
    table(devices)
    if devices:
        device_map = {row["id"]: row for row in devices}
        did = st.selectbox("Select device", list(device_map), format_func=lambda x: f"{device_map[x]['serial_number']} · {device_map[x]['migration_status']}")
        device = device_map[did]
        status = device["migration_status"]
        st.markdown(f"**Current MDM:** {device['current_mdm']}  |  **Status:** {status}")
        if status == "Pending":
            risk = classify_migration_risk(did)
            a, b = st.columns(2)
            a.metric("Readiness", f"{risk['readiness_score']}%")
            b.metric("Risk", risk["risk_level"])
            if risk["failed_checks"]:
                st.warning("Failed checks: " + ", ".join(risk["failed_checks"]))
            st.write(risk["recommended_action"])
            if st.button("Schedule pilot migration", disabled=risk["risk_level"] != "Low"):
                run_action(schedule_pilot_migration, did)
        elif status == "Pilot Scheduled":
            with st.form("migration_request"):
                reason = st.text_input("Migration justification", value="Scheduled pilot migration")
                submit = st.form_submit_button("Request migration approval")
            if submit:
                run_action(request, "EXECUTE_MIGRATION", f"Device #{did}", {"device_id": did}, reason)
        elif status == "Validation Pending":
            with st.form("validation"):
                st.caption("Simulated validation inputs, not device telemetry.")
                enrollment = st.checkbox("Enrollment verified")
                connectivity = st.checkbox("Connectivity verified")
                security = st.checkbox("Security verified")
                submit = st.form_submit_button("Record validation results")
            if submit:
                run_action(validate_migration, did, enrollment, connectivity, security)
        elif status == "Validation Failed":
            with st.form("rollback_request"):
                reason = st.text_input("Rollback reason", value="Connectivity validation failed")
                submit = st.form_submit_button("Request rollback approval")
            if submit:
                run_action(request, "ROLLBACK_MIGRATION", f"Device #{did}", {"device_id": did, "reason": reason}, reason)
        else:
            st.info("Migration workflow has reached a terminal state.")
        st.subheader("Selected device migration history")
        table(records("SELECT created_at, migration_stage, status, notes FROM migration_logs WHERE device_id = ? ORDER BY id", (did,)))

elif page == "Approvals":
    st.title("Change approvals")
    st.warning("The engineer and manager identities are fictional. This local UI demonstrates separation-of-duties logic, not authenticated access control.")
    rows = records("SELECT * FROM approvals ORDER BY id DESC")
    table(rows)
    pending = {r["id"]: r for r in rows if r["status"] == "Pending"}
    if pending:
        with st.form("approval_decision"):
            aid = st.selectbox("Pending approval", list(pending), format_func=lambda x: f"#{x} · {pending[x]['action']} · {pending[x]['resource']}")
            st.caption(f"Simulated approver: {MANAGER}")
            decision = st.radio("Decision", ["Approved", "Rejected"], horizontal=True)
            notes = st.text_area("Decision notes (required for rejection)")
            submit = st.form_submit_button("Record decision")
        if submit:
            run_action(decide_approval, aid, MANAGER, decision, notes)
    approved = {r["id"]: r for r in rows if r["status"] == "Approved"}
    if approved:
        aid = st.selectbox("Approved operation", list(approved), format_func=lambda x: f"#{x} · {approved[x]['action']} · {approved[x]['resource']}")
        st.json(json.loads(approved[aid]["payload"]))
        if st.button("Execute approved operation", type="primary"):
            run_action(execute_approved, aid)
    if not pending and not approved:
        st.info("No pending or approved operations. Create a request from the lifecycle or migration workspace.")

else:
    st.title("Audit trail")
    rows = records("SELECT * FROM audit_logs ORDER BY id DESC")
    actions = sorted({r["action"] for r in rows})
    selected = st.multiselect("Filter by action", actions)
    filtered = [r for r in rows if not selected or r["action"] in selected]
    table(filtered)
    if filtered:
        st.download_button("Export audit CSV", pd.DataFrame(filtered).to_csv(index=False), "demo_audit_log.csv", "text/csv")
    st.caption("Local demo audit records are not tamper-proof production logs.")
