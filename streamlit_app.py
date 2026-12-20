
import os
import sqlite3
from pathlib import Path
from datetime import datetime
from io import BytesIO

import qrcode
import streamlit as st
from twilio.rest import Client

# ---------------- CONFIGURATION ----------------

st.set_page_config(
    page_title="HealthCamp Queue Management",
    page_icon="🏥",
    layout="wide"
)

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "queue.db"

PRIORITY_ORDER = {
    "Emergency": 0,
    "Elderly": 1,
    "Pregnant": 1,
    "Disabled": 1,
    "Normal": 2
}

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")


# ---------------- DATABASE ----------------

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS patients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                age INTEGER NOT NULL,
                gender TEXT NOT NULL,
                phone TEXT,
                priority TEXT NOT NULL DEFAULT 'Normal',
                status TEXT NOT NULL DEFAULT 'Waiting',
                created_at TEXT NOT NULL,
                called_at TEXT,
                completed_at TEXT
            )
        """)
        conn.commit()


def get_patient(token):
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM patients WHERE token = ?",
            (token.upper(),)
        ).fetchone()


def get_waiting_patients():
    with get_db() as conn:
        return conn.execute("""
            SELECT * FROM patients
            WHERE status = 'Waiting'
            ORDER BY
                CASE priority
                    WHEN 'Emergency' THEN 0
                    WHEN 'Elderly' THEN 1
                    WHEN 'Pregnant' THEN 1
                    WHEN 'Disabled' THEN 1
                    ELSE 2
                END,
                id ASC
        """).fetchall()


def get_position(token):
    waiting = get_waiting_patients()
    patient = get_patient(token)

    if patient is None or patient["status"] != "Waiting":
        return None

    for index, item in enumerate(waiting, start=1):
        if item["id"] == patient["id"]:
            return index

    return None


def make_token(conn):
    rows = conn.execute("SELECT token FROM patients").fetchall()
    numbers = [
        int(row["token"])
        for row in rows
        if str(row["token"]).isdigit()
    ]
    return str(max(numbers, default=100) + 1)


# ---------------- QR CODE ----------------

def make_qr(token):
    if PUBLIC_BASE_URL:
        url = f"{PUBLIC_BASE_URL}/?token={token}"
    else:
        url = f"http://localhost:8501/?token={token}"

    qr = qrcode.QRCode(box_size=8, border=3)
    qr.add_data(url)
    qr.make(fit=True)

    image = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)

    return buffer, url


# ---------------- SMS ----------------

def send_sms(phone, token, status_url):
    sid = os.environ.get("TWILIO_ACCOUNT_SID")
    auth = os.environ.get("TWILIO_AUTH_TOKEN")
    from_number = os.environ.get("TWILIO_PHONE_NUMBER")

    if not all([sid, auth, from_number, phone]):
        return False, "SMS settings are not configured."

    try:
        client = Client(sid, auth)
        client.messages.create(
            body=(
                f"Health Camp: Your token is {token}. "
                f"Check your queue status: {status_url}"
            ),
            from_=from_number,
            to=phone
        )
        return True, "SMS sent successfully."

    except Exception:
        return False, "SMS could not be sent. Check Twilio settings."


# ---------------- LOGIN ----------------

def login_page():
    st.markdown(
        "<h1 style='text-align:center;color:#0875ed'>🏥 HealthCamp</h1>",
        unsafe_allow_html=True
    )
    st.markdown(
        "<h3 style='text-align:center'>Staff Login</h3>",
        unsafe_allow_html=True
    )

    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button(
            "🔐 Login",
            use_container_width=True
        )

    if submitted:
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            st.session_state.logged_in = True
            st.rerun()
        else:
            st.error("Invalid username or password.")

    st.caption("Only authorised health camp staff can access patient records.")


# ---------------- PUBLIC TOKEN STATUS ----------------

def public_status_page(token):
    patient = get_patient(token)

    st.title("🏥 HealthCamp")
    st.subheader("Your Token Status")

    if patient is None:
        st.error("Token not found. Please check your token.")
        return

    position = get_position(token)

    st.metric("Your Token Number", patient["token"])

    if patient["status"] == "Waiting":
        st.info("⏳ Your token is waiting.")
        st.metric("Queue Position", position or "Not available")
        st.metric(
            "Estimated Waiting Time",
            f"{max((position or 1) - 1, 0) * 5} minutes"
        )
    elif patient["status"] == "Serving":
        st.success("🩺 It is your turn. Please proceed for consultation.")
    else:
        st.success("✅ Your consultation is completed.")

    st.caption(
        "This page displays only your token status. "
        "Personal information is available only to authorised staff."
    )


# ---------------- DASHBOARD ----------------

def dashboard_page():
    st.title("🏥 HealthCamp Dashboard")
    st.write("Digital Queue Management System")

    with get_db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM patients"
        ).fetchone()[0]

        waiting = conn.execute(
            "SELECT COUNT(*) FROM patients WHERE status='Waiting'"
        ).fetchone()[0]

        serving = conn.execute(
            "SELECT COUNT(*) FROM patients WHERE status='Serving'"
        ).fetchone()[0]

        completed = conn.execute(
            "SELECT COUNT(*) FROM patients WHERE status='Completed'"
        ).fetchone()[0]

        current = conn.execute("""
            SELECT token, name, priority
            FROM patients
            WHERE status='Serving'
            ORDER BY called_at DESC LIMIT 1
        """).fetchone()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("👥 Total Patients", total)
    c2.metric("⏳ Waiting", waiting)
    c3.metric("🩺 Serving", serving)
    c4.metric("✅ Completed", completed)

    st.divider()

    st.subheader("🩺 Current Consultation")

    if current:
        st.success(
            f"Now serving Token {current['token']} — {current['name']}"
        )
    else:
        st.info("No patient is currently being served.")

    st.subheader("📋 Recent Registrations")

    with get_db() as conn:
        recent = conn.execute("""
            SELECT token, name, priority, status, created_at
            FROM patients ORDER BY id DESC LIMIT 8
        """).fetchall()

    if recent:
        st.dataframe(
            [dict(row) for row in recent],
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("No patients registered yet.")


# ---------------- REGISTER PATIENT ----------------

def register_page():
    st.title("➕ Register New Patient")
    st.write("Patient registration is performed by authorised staff only.")

    with st.form("register_patient"):
        name = st.text_input("Patient Name")
        age = st.number_input("Age", min_value=0, max_value=120, value=25)
        gender = st.selectbox(
            "Gender", ["Female", "Male", "Other"]
        )
        phone = st.text_input("Phone Number")
        priority = st.selectbox(
            "Priority",
            ["Normal", "Emergency", "Elderly", "Pregnant", "Disabled"]
        )

        submitted = st.form_submit_button(
            "🎫 Register & Generate Token",
            use_container_width=True
        )

    if submitted:
        if not name.strip():
            st.error("Please enter the patient name.")
            return

        with get_db() as conn:
            token = make_token(conn)

            conn.execute("""
                INSERT INTO patients
                (token, name, age, gender, phone, priority, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'Waiting', ?)
            """, (
                token,
                name.strip(),
                age,
                gender,
                phone.strip(),
                priority,
                datetime.now().isoformat(timespec="seconds")
            ))
            conn.commit()

        st.session_state.last_registered_token = token
        st.rerun()

    token = st.session_state.get("last_registered_token")

    if token:
        patient = get_patient(token)

        if patient:
            st.success("🎉 Patient registered successfully!")

            st.markdown(
                f"<h1 style='text-align:center;color:#0875ed'>"
                f"Token {token}</h1>",
                unsafe_allow_html=True
            )

            st.write(f"**Patient:** {patient['name']}")
            st.write(f"**Priority:** {patient['priority']}")

            qr_image, status_url = make_qr(token)

            st.image(qr_image, caption="Scan to check token status", width=220)

            st.code(status_url)

            sent, message = send_sms(
                patient["phone"], token, status_url
            )
            if sent:
                st.success(message)
            else:
                st.warning(message)

            if st.button("➕ Register Next Patient"):
                del st.session_state["last_registered_token"]
                st.rerun()


# ---------------- QUEUE MANAGEMENT ----------------

def queue_page():
    st.title("🎫 Token Queue Management")

    waiting = get_waiting_patients()

    with get_db() as conn:
        serving = conn.execute("""
            SELECT * FROM patients
            WHERE status='Serving'
            ORDER BY called_at DESC
        """).fetchall()

    st.subheader("🩺 Currently Serving")

    if serving:
        for patient in serving:
            with st.container(border=True):
                st.write(
                    f"**Token {patient['token']} — {patient['name']}**"
                )
                if st.button(
                    f"✅ Complete Token {patient['token']}",
                    key=f"complete_{patient['id']}"
                ):
                    with get_db() as conn:
                        conn.execute("""
                            UPDATE patients
                            SET status='Completed', completed_at=?
                            WHERE id=? AND status='Serving'
                        """, (
                            datetime.now().isoformat(timespec="seconds"),
                            patient["id"]
                        ))
                        conn.commit()
                    st.rerun()
    else:
        st.info("No patient is currently being served.")

    st.divider()
    st.subheader("⏳ Waiting Queue")

    if waiting:
        st.dataframe(
            [
                {
                    "Token": p["token"],
                    "Patient": p["name"],
                    "Priority": p["priority"],
                    "Status": p["status"]
                }
                for p in waiting
            ],
            use_container_width=True,
            hide_index=True
        )

        if st.button("📢 Call Next Patient", type="primary"):
            with get_db() as conn:
                conn.execute("""
                    UPDATE patients
                    SET status='Waiting', called_at=NULL
                    WHERE status='Serving'
                """)
                conn.execute("""
                    UPDATE patients
                    SET status='Serving', called_at=?
                    WHERE id=?
                """, (
                    datetime.now().isoformat(timespec="seconds"),
                    waiting[0]["id"]
                ))
                conn.commit()
            st.success(f"Calling token {waiting[0]['token']}")
            st.rerun()
    else:
        st.info("There are no waiting patients.")


# ---------------- PATIENT RECORDS ----------------

def patients_page():
    st.title("👨‍⚕️ Patient Records")

    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM patients ORDER BY id DESC"
        ).fetchall()

    if rows:
        st.dataframe(
            [dict(row) for row in rows],
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("No patient records available.")


# ---------------- CHECK TOKEN ----------------

def check_token_page():
    st.title("🔍 Check Patient Token")

    token = st.text_input("Enter Token Number")

    if st.button("Search Token"):
        patient = get_patient(token.strip())

        if patient:
            st.success("Patient record found.")
            st.write(f"**Token:** {patient['token']}")
            st.write(f"**Name:** {patient['name']}")
            st.write(f"**Age:** {patient['age']}")
            st.write(f"**Gender:** {patient['gender']}")
            st.write(f"**Phone:** {patient['phone']}")
            st.write(f"**Priority:** {patient['priority']}")
            st.write(f"**Status:** {patient['status']}")

            position = get_position(token.strip())
            if position:
                st.write(f"**Queue Position:** {position}")
        else:
            st.error("Token not found.")


# ---------------- MAIN APPLICATION ----------------

init_db()

# Public QR token status is displayed without staff login.
public_token = st.query_params.get("token")

if public_token:
    public_status_page(public_token)
    st.stop()

if "logged_in" not in st.session_state:
    st.session_state.logged_in = False

if not st.session_state.logged_in:
    login_page()
    st.stop()

# Staff navigation
st.sidebar.title("🏥 HealthCamp")
st.sidebar.caption("Staff Administration")

page = st.sidebar.radio(
    "Navigation",
    [
        "Dashboard",
        "Register Patient",
        "Token Queue",
        "Patient Records",
        "Check Token"
    ]
)

if st.sidebar.button("🚪 Logout"):
    st.session_state.logged_in = False
    st.rerun()

if page == "Dashboard":
    dashboard_page()
elif page == "Register Patient":
    register_page()
elif page == "Token Queue":
    queue_page()
elif page == "Patient Records":
    patients_page()
elif page == "Check Token":
    check_token_page()
