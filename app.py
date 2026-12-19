from datetime import datetime
from pathlib import Path
from functools import wraps
import os
import sqlite3
import base64
from io import BytesIO

import qrcode
from flask import Flask, flash, redirect, render_template, request, url_for, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-for-your-project")
BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "queue.db"

PRIORITY_ORDER = {"Emergency": 0, "Elderly": 1, "Pregnant": 1, "Disabled": 1, "Normal": 2}
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")


def admin_required(function):
    @wraps(function)
    def decorated_function(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("login"))
        return function(*args, **kwargs)
    return decorated_function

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


def get_patients():
    with get_db() as conn:
        rows = conn.execute("""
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
    return rows


def make_token(conn):
    # Generates 101, 102, 103... and does not reuse numbers after deletion.
    rows = conn.execute("SELECT token FROM patients").fetchall()
    numeric_tokens = []
    for row in rows:
        value = str(row["token"])
        if value.isdigit():
            numeric_tokens.append(int(value))
    return str(max(numeric_tokens, default=100) + 1)


def make_qr_data(token):
    # Use PUBLIC_BASE_URL on deployment if the app is behind a proxy/domain.
    base_url = os.environ.get("PUBLIC_BASE_URL", request.url_root.rstrip("/"))
    status_url = f"{base_url}/status/{token}"
    qr = qrcode.QRCode(box_size=7, border=2)
    qr.add_data(status_url)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}", status_url


def send_sms(phone, token, status_url):
    """Send SMS only when Twilio environment variables are configured."""
    sid = os.environ.get("TWILIO_ACCOUNT_SID")
    auth = os.environ.get("TWILIO_AUTH_TOKEN")
    from_number = os.environ.get("TWILIO_PHONE_NUMBER")
    if not all([sid, auth, from_number, phone]):
        return False, "SMS not configured; token and QR link are still available."

    try:
        from twilio.rest import Client
        message = (
            f"Health Camp: Your token is {token}. "
            f"Priority: registered. Check your live queue status: {status_url}"
        )
        Client(sid, auth).messages.create(body=message, from_=from_number, to=phone)
        return True, "SMS sent successfully."
    except Exception as exc:
        app.logger.exception("SMS sending failed")
        return False, "SMS could not be sent. Check SMS gateway settings and phone number."

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session["admin_logged_in"] = True
            flash("Welcome Admin!", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid username or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have logged out successfully.", "success")
    return redirect(url_for("login"))
@app.route("/")
@admin_required
def dashboard():
    with get_db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
        waiting = conn.execute("SELECT COUNT(*) FROM patients WHERE status='Waiting'").fetchone()[0]
        serving = conn.execute("SELECT COUNT(*) FROM patients WHERE status='Serving'").fetchone()[0]
        served = conn.execute("SELECT COUNT(*) FROM patients WHERE status='Completed'").fetchone()[0]
        current = conn.execute(
            "SELECT * FROM patients WHERE status='Serving' ORDER BY called_at DESC LIMIT 1"
        ).fetchone()
        recent = conn.execute("SELECT * FROM patients ORDER BY id DESC LIMIT 8").fetchall()
        avg_row = conn.execute("""
            SELECT AVG((julianday(completed_at)-julianday(created_at))*1440)
            FROM patients WHERE status='Completed' AND completed_at IS NOT NULL
        """).fetchone()
    average_wait = round(avg_row[0]) if avg_row and avg_row[0] is not None else 0
    return render_template(
        "dashboard.html", total=total, waiting=waiting, serving=serving,
        served=served, current=current, recent=recent, average_wait=average_wait
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        age_text = request.form.get("age", "").strip()
        gender = request.form.get("gender", "").strip()
        phone = request.form.get("phone", "").strip()
        priority = request.form.get("priority", "Normal").strip()

        if not name or not age_text or not gender:
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("register"))
        try:
            age = int(age_text)
            if age < 0 or age > 120:
                raise ValueError
        except ValueError:
            flash("Please enter a valid age between 0 and 120.", "error")
            return redirect(url_for("register"))
        if priority not in PRIORITY_ORDER:
            priority = "Normal"

        with get_db() as conn:
            token = make_token(conn)
            conn.execute("""
                INSERT INTO patients (token, name, age, gender, phone, priority, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'Waiting', ?)
            """, (token, name, age, gender, phone, priority, datetime.now().isoformat(timespec="seconds")))
            conn.commit()

        qr_data, status_url = make_qr_data(token)
        sent, sms_message = send_sms(phone, token, status_url)
        if sent:
            flash(f"Patient registered. Token {token}. SMS sent to the patient.", "success")
        else:
            flash(f"Patient registered. Token {token}. {sms_message}", "error")
        return render_template(
            "patient_status.html", patient=get_patient(token),
            position=get_position(token), estimated_wait=max((get_position(token) or 1) - 1, 0) * 5,
            qr_data=qr_data, status_url=status_url, registration_result=True,
            sms_message=sms_message
        )

    return render_template("register.html")


def get_patient(token):
    with get_db() as conn:
        return conn.execute("SELECT * FROM patients WHERE token=?", (token.upper(),)).fetchone()


def get_position(token):
    waiting = get_patients()
    patient = get_patient(token)
    if patient is None:
        return None
    return next((i for i, p in enumerate(waiting, start=1) if p["id"] == patient["id"]), None)


@app.route("/queue")
def queue():
    waiting = get_patients()
    with get_db() as conn:
        serving = conn.execute(
            "SELECT * FROM patients WHERE status='Serving' ORDER BY called_at DESC"
        ).fetchall()
    return render_template("queue.html", waiting=waiting, serving=serving)


@app.route("/call-next", methods=["POST"])
def call_next():
    waiting = get_patients()
    if not waiting:
        flash("There are no waiting patients.", "error")
        return redirect(url_for("queue"))
    patient_id = waiting[0]["id"]
    with get_db() as conn:
        conn.execute("UPDATE patients SET status='Waiting', called_at=NULL WHERE status='Serving'")
        conn.execute(
            "UPDATE patients SET status='Serving', called_at=? WHERE id=?",
            (datetime.now().isoformat(timespec="seconds"), patient_id)
        )
        conn.commit()
    flash(f"Now calling token {waiting[0]['token']}.", "success")
    return redirect(url_for("queue"))


@app.route("/complete/<int:patient_id>", methods=["POST"])
def complete(patient_id):
    with get_db() as conn:
        conn.execute(
            "UPDATE patients SET status='Completed', completed_at=? WHERE id=? AND status='Serving'",
            (datetime.now().isoformat(timespec="seconds"), patient_id)
        )
        conn.commit()
    flash("Consultation completed. Patient record updated.", "success")
    return redirect(url_for("queue"))


@app.route("/status", methods=["GET", "POST"])
def check_status():
    if request.method == "POST":
        token = request.form.get("token", "").strip().upper()
        return redirect(url_for("patient_status", token=token))
    return render_template("status_search.html")


@app.route("/status/<token>")
def patient_status(token):
    patient = get_patient(token)
    if patient is None:
        flash("Token not found. Please check the token and try again.", "error")
        return redirect(url_for("check_status"))
    position = get_position(token)
    estimated_wait = (position - 1) * 5 if position else 0
    qr_data, status_url = make_qr_data(patient["token"])
    return render_template(
        "patient_status.html", patient=patient, position=position,
        estimated_wait=estimated_wait, qr_data=qr_data, status_url=status_url,
        registration_result=False, sms_message=None
    )


@app.route("/patients")
def patients():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM patients ORDER BY id DESC").fetchall()
    return render_template("patients.html", patients=rows)


# Initialise the database for both local Python and hosted Gunicorn runs.
init_db()

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
