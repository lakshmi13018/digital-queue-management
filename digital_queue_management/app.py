from datetime import datetime
from pathlib import Path
import sqlite3

from flask import Flask, flash, redirect, render_template, request, url_for

app = Flask(__name__)
app.secret_key = "change-this-secret-key-for-your-project"
BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "queue.db"

PRIORITY_ORDER = {"Emergency": 0, "Elderly": 1, "Pregnant": 1, "Disabled": 1, "Normal": 2}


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
    today = datetime.now().strftime("%Y%m%d")
    count = conn.execute(
        "SELECT COUNT(*) FROM patients WHERE token LIKE ?", (f"HC{today}-%",)
    ).fetchone()[0] + 1
    return f"HC{today}-{count:03d}"


@app.route("/")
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
        flash(f"Patient registered successfully. Token: {token}", "success")
        return redirect(url_for("patient_status", token=token))

    return render_template("register.html")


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
        # Keep one active patient at a time for this starter demonstration.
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
    flash("Patient marked as completed.", "success")
    return redirect(url_for("queue"))


@app.route("/status", methods=["GET", "POST"])
def check_status():
    if request.method == "POST":
        token = request.form.get("token", "").strip().upper()
        return redirect(url_for("patient_status", token=token))
    return render_template("status_search.html")


@app.route("/status/<token>")
def patient_status(token):
    with get_db() as conn:
        patient = conn.execute("SELECT * FROM patients WHERE token=?", (token.upper(),)).fetchone()
        waiting = get_patients()
    if patient is None:
        flash("Token not found. Please check the token and try again.", "error")
        return redirect(url_for("check_status"))
    position = next((i for i, p in enumerate(waiting, start=1) if p["id"] == patient["id"]), None)
    # Basic estimate: assume approximately 5 minutes per person ahead.
    estimated_wait = (position - 1) * 5 if position else 0
    return render_template(
        "patient_status.html", patient=patient, position=position,
        estimated_wait=estimated_wait
    )


@app.route("/patients")
def patients():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM patients ORDER BY id DESC").fetchall()
    return render_template("patients.html", patients=rows)

init_db()
if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
